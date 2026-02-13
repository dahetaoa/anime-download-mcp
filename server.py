import os
from typing import Any, Literal

import httpx
import qbittorrentapi
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

# 项目基于 Anime Garden API 深度定制，固定使用该地址，不开放环境变量覆盖。
ANIME_GARDEN_API_BASE = "https://api.animes.garden"
QB_URL = os.environ.get("QB_URL", "http://localhost:8080")
QB_USERNAME = os.environ.get("QB_USERNAME", "admin")
QB_PASSWORD = os.environ.get("QB_PASSWORD", "adminadmin")

mcp = FastMCP(
    "anime-download",
    host="0.0.0.0",
    port=int(os.environ.get("PORT", "8000")),
    transport_security={"enable_dns_rebinding_protection": False},
)


def _get_qb_client(
    qb_url: str = "",
    qb_username: str = "",
    qb_password: str = "",
) -> qbittorrentapi.Client:
    return qbittorrentapi.Client(
        host=qb_url or QB_URL,
        username=qb_username or QB_USERNAME,
        password=qb_password or QB_PASSWORD,
    )


def _format_size(size_kb: int) -> str:
    if size_kb < 1024:
        return f"{size_kb} KB"
    size_mb = size_kb / 1024
    if size_mb < 1024:
        return f"{size_mb:.1f} MB"
    return f"{size_mb / 1024:.2f} GB"


def _parse_resource_id(resource_id: str) -> tuple[str, str]:
    value = resource_id.strip()
    if not value:
        raise ValueError("Error: resource_id is required. Expected '<provider>/<provider_id>'.")

    if "/" not in value:
        raise ValueError("Error: Invalid resource_id format. Expected '<provider>/<provider_id>'.")

    provider, provider_id = value.split("/", 1)
    provider = provider.strip()
    provider_id = provider_id.strip()

    if not provider or not provider_id:
        raise ValueError("Error: Invalid resource_id format. Expected '<provider>/<provider_id>'.")

    return provider, provider_id


def _normalize_resource_ids(resource_ids: list[str]) -> list[str]:
    if not resource_ids:
        raise ValueError("Error: resource_ids is required and must contain at least one item.")

    normalized: list[str] = []
    for value in resource_ids:
        if not isinstance(value, str):
            raise ValueError("Error: resource_ids must be a list of strings.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Error: resource_ids contains an empty value.")
        normalized.append(cleaned)

    return normalized


@mcp.tool()
async def search_anime(query: str, page: int = 1, page_size: int = 20) -> list[dict]:
    """Search anime resources from Anime Garden and return safe metadata only.
    Magnet links are resolved server-side and are never returned by this tool.

    Args:
        query: Search keywords (e.g. "葬送的芙莉莲", "Frieren")
        page: Page number (default: 1)
        page_size: Results per page (default: 20)

    Returns:
        A list of dict items with fields:
        `resource_id`, `title`, `size`, `date`, `fansub`.

    Examples:
        search_anime(query="葬送的芙莉莲")
        search_anime(query="Frieren", page=2, page_size=10)
    """
    params: dict = {"page": page, "pageSize": page_size, "search": query}

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(
            f"{ANIME_GARDEN_API_BASE}/resources",
            params=params,
        )
        resp.raise_for_status()
        data = resp.json()

    results = []
    for r in data.get("resources", []):
        provider = r.get("provider", "")
        provider_id = r.get("providerId", "")
        results.append({
            "resource_id": f"{provider}/{provider_id}" if provider and provider_id else "",
            "title": r["title"],
            "size": _format_size(r.get("size", 0)),
            "date": r.get("createdAt", ""),
            "fansub": r.get("fansub", {}).get("name", "") if r.get("fansub") else "",
        })
    return results


@mcp.tool()
async def download_anime(
    resource_ids: list[str],
    qb_save_path: str = "",
    qb_url: str = "",
    qb_username: str = "",
    qb_password: str = "",
) -> dict[str, Any]:
    """Add one or more anime downloads to QBittorrent by `resource_ids`.
    The MCP server resolves magnet links internally, then calls QB Web API.

    Args:
        resource_ids: One or more resource identifiers in format "<provider>/<provider_id>".
            Example: ["dmhy/713069", "ani/123456"]
        qb_save_path: Optional save directory for this call only.
            If empty, QB server default download path is used.
        qb_url: QBittorrent server URL (optional, falls back to env/dotenv)
        qb_username: QBittorrent username (optional, falls back to env/dotenv)
        qb_password: QBittorrent password (optional, falls back to env/dotenv)

    Returns:
        A summary object with fields `requested`, `started`, `failed`, and `results`.
        Each `results` item includes: `resource_id`, `title`, `status`, `message`.

    Examples:
        download_anime(resource_ids=["dmhy/713069"])
        download_anime(
            resource_ids=["dmhy/713069", "ani/123456"],
            qb_save_path="/data/anime"
        )
        download_anime(
            resource_ids=["dmhy/713069"],
            qb_url="http://192.168.1.10:8080",
            qb_username="admin",
            qb_password="adminadmin"
        )
    """
    try:
        normalized_resource_ids = _normalize_resource_ids(resource_ids)
    except ValueError as e:
        return {
            "requested": 0,
            "started": 0,
            "failed": 1,
            "results": [{"resource_id": "", "title": "", "status": "failed", "message": str(e)}],
        }

    prepared_downloads: list[tuple[int, str, str, str]] = []
    result_slots: list[dict[str, str] | None] = [None] * len(normalized_resource_ids)
    normalized_qb_save_path = qb_save_path.strip()

    async with httpx.AsyncClient(timeout=30) as client:
        for index, resource_id in enumerate(normalized_resource_ids):
            try:
                provider, provider_id = _parse_resource_id(resource_id)
            except ValueError as e:
                result_slots[index] = {
                    "resource_id": resource_id,
                    "title": "",
                    "status": "failed",
                    "message": str(e),
                }
                continue

            try:
                resp = await client.get(f"{ANIME_GARDEN_API_BASE}/detail/{provider}/{provider_id}")
                if resp.status_code == 404:
                    result_slots[index] = {
                        "resource_id": resource_id,
                        "title": "",
                        "status": "failed",
                        "message": f"Error: Resource {provider}/{provider_id} not found.",
                    }
                    continue
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                result_slots[index] = {
                    "resource_id": resource_id,
                    "title": "",
                    "status": "failed",
                    "message": f"Error resolving resource {provider}/{provider_id}: {e}",
                }
                continue

            resource = data.get("resource", {})
            title = resource.get("title", f"Resource {provider}/{provider_id}")

            magnet = resource.get("magnet", "")
            tracker = resource.get("tracker", "")
            if magnet and tracker:
                magnet = magnet + tracker

            if not magnet:
                result_slots[index] = {
                    "resource_id": resource_id,
                    "title": title,
                    "status": "failed",
                    "message": f"Error: No magnet link found for resource {provider}/{provider_id}.",
                }
                continue

            prepared_downloads.append((index, resource_id, title, magnet))

    if prepared_downloads:
        qb_client = _get_qb_client(qb_url, qb_username, qb_password)
        try:
            qb_client.auth_log_in()
            for index, resource_id, title, magnet in prepared_downloads:
                try:
                    add_kwargs: dict[str, str] = {}
                    if normalized_qb_save_path:
                        add_kwargs["save_path"] = normalized_qb_save_path
                    add_result = qb_client.torrents_add(urls=magnet, **add_kwargs)
                    if add_result == "Ok.":
                        result_slots[index] = {
                            "resource_id": resource_id,
                            "title": title,
                            "status": "started",
                            "message": (
                                f"Download started for: {title}"
                                if not normalized_qb_save_path
                                else f"Download started for: {title} (save_path={normalized_qb_save_path})"
                            ),
                        }
                    else:
                        result_slots[index] = {
                            "resource_id": resource_id,
                            "title": title,
                            "status": "failed",
                            "message": f"Failed to add torrent: {add_result}",
                        }
                except Exception as e:
                    result_slots[index] = {
                        "resource_id": resource_id,
                        "title": title,
                        "status": "failed",
                        "message": f"Error adding torrent: {e}",
                    }
        except qbittorrentapi.LoginFailed as e:
            for index, resource_id, title, _ in prepared_downloads:
                result_slots[index] = {
                    "resource_id": resource_id,
                    "title": title,
                    "status": "failed",
                    "message": f"QBittorrent login failed: {e}",
                }
        except qbittorrentapi.APIConnectionError as e:
            for index, resource_id, title, _ in prepared_downloads:
                result_slots[index] = {
                    "resource_id": resource_id,
                    "title": title,
                    "status": "failed",
                    "message": f"QBittorrent connection error: {e}",
                }
        except Exception as e:
            for index, resource_id, title, _ in prepared_downloads:
                result_slots[index] = {
                    "resource_id": resource_id,
                    "title": title,
                    "status": "failed",
                    "message": f"Error adding torrent: {e}",
                }
        finally:
            try:
                qb_client.auth_log_out()
            except Exception:
                pass

    results: list[dict[str, str]] = []
    for index, item in enumerate(result_slots):
        if item is None:
            results.append({
                "resource_id": normalized_resource_ids[index],
                "title": "",
                "status": "failed",
                "message": "Error: Unknown failure.",
            })
        else:
            results.append(item)

    started = sum(1 for item in results if item.get("status") == "started")
    failed = len(results) - started
    return {
        "requested": len(normalized_resource_ids),
        "started": started,
        "failed": failed,
        "results": results,
    }


@mcp.tool()
async def list_qbittorrent_progress(
    status_filter: Literal["all", "downloading", "seeding", "completed", "paused", "active", "errored"] = "all",
    delete_hashes: str = "",
    delete_files: bool = False,
    qb_url: str = "",
    qb_username: str = "",
    qb_password: str = "",
) -> list[dict]:
    """List download progress from QBittorrent, with optional pre-delete action.
    If `delete_hashes` is provided, matching torrents are deleted before listing.

    Args:
        status_filter: Filter torrents by status. Options: 'all', 'downloading', 'seeding',
            'completed', 'paused', 'active', 'errored' (default: 'all')
        delete_hashes: Optional torrent hash or multiple hashes separated by "|".
        delete_files: When deleting torrents, whether to also delete downloaded files (default: False).
        qb_url: QBittorrent server URL (optional, falls back to env/dotenv)
        qb_username: QBittorrent username (optional, falls back to env/dotenv)
        qb_password: QBittorrent password (optional, falls back to env/dotenv)

    Returns:
        A list of dict items with fields:
        `hash`, `name`, `progress`, `state`, `dlspeed`, `eta`.
        On failure, returns a single-item list with `error`.

    Examples:
        list_qbittorrent_progress(status_filter="all")
        list_qbittorrent_progress(
            status_filter="all",
            delete_hashes="8c212779b4abde7c6bc608063a0d008b7e40ce32",
            delete_files=False
        )
        list_qbittorrent_progress(
            status_filter="all",
            delete_hashes="hash1|hash2",
            delete_files=True
        )
    """
    try:
        qb_client = _get_qb_client(qb_url, qb_username, qb_password)
        qb_client.auth_log_in()
        try:
            normalized_delete_hashes = delete_hashes.strip()
            if normalized_delete_hashes:
                qb_client.torrents_delete(
                    delete_files=delete_files,
                    torrent_hashes=normalized_delete_hashes,
                )
            torrents = qb_client.torrents_info(status_filter=status_filter)
        finally:
            try:
                qb_client.auth_log_out()
            except Exception:
                pass

        results = []
        for t in torrents:
            eta = t.eta
            if eta == 8640000:
                eta_str = "∞"
            elif eta < 60:
                eta_str = f"{eta}s"
            elif eta < 3600:
                eta_str = f"{eta // 60}m {eta % 60}s"
            else:
                eta_str = f"{eta // 3600}h {(eta % 3600) // 60}m"

            dlspeed = t.dlspeed
            if dlspeed < 1024:
                speed_str = f"{dlspeed} B/s"
            elif dlspeed < 1024 * 1024:
                speed_str = f"{dlspeed / 1024:.1f} KB/s"
            else:
                speed_str = f"{dlspeed / (1024 * 1024):.1f} MB/s"

            results.append({
                "hash": getattr(t, "hash", ""),
                "name": t.name,
                "progress": f"{t.progress * 100:.1f}%",
                "state": t.state,
                "dlspeed": speed_str,
                "eta": eta_str,
            })
        return results

    except qbittorrentapi.LoginFailed as e:
        return [{"error": f"QBittorrent login failed: {e}"}]
    except qbittorrentapi.APIConnectionError as e:
        return [{"error": f"QBittorrent connection error: {e}"}]
    except Exception as e:
        return [{"error": f"Error: {e}"}]


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
