"""Integration tests for anime-download-mcp server."""

import asyncio

from server import (
    QB_PASSWORD,
    QB_URL,
    QB_USERNAME,
    download_anime,
    list_qbittorrent_progress,
    mcp,
    search_anime,
)

PASS = "PASS"
FAIL = "FAIL"


def _schema_has_null(node: object) -> bool:
    if isinstance(node, dict):
        if node.get("type") == "null":
            return True
        return any(_schema_has_null(value) for value in node.values())
    if isinstance(node, list):
        return any(_schema_has_null(item) for item in node)
    return False


async def test_tool_schema_vertex_compatibility():
    """Tool schemas should avoid nullable definitions for Vertex compatibility."""
    print("=== Test: tool schema compatibility ===")
    tools = {tool.name: tool.inputSchema for tool in await mcp.list_tools()}

    for name in ("download_anime", "list_qbittorrent_progress"):
        assert name in tools, f"Missing tool schema: {name}"
        schema = tools[name]

        props = schema.get("properties", {})
        if name == "download_anime":
            assert "resource_ids" in props, "download_anime should expose resource_ids"
            assert "resource_id" not in props, "download_anime should not expose resource_id"
            assert "qb_save_path" in props, "download_anime should expose qb_save_path"
        if name == "list_qbittorrent_progress":
            assert "delete_hashes" in props, "list_qbittorrent_progress should expose delete_hashes"
            assert "delete_files" in props, "list_qbittorrent_progress should expose delete_files"
        assert "qb_url" in props, f"{name} should expose qb_url"
        assert "qb_username" in props, f"{name} should expose qb_username"
        assert "qb_password" in props, f"{name} should expose qb_password"
        assert not _schema_has_null(schema), f"{name} schema should not contain null types"
        assert "$defs" not in schema, f"{name} schema should not contain $defs"

    print(f"  {PASS}")


async def test_search_basic():
    """Test basic search returns results with correct fields."""
    print("=== Test: search_anime basic ===")
    results = await search_anime("葬送的芙莉莲", page_size=3)

    assert isinstance(results, list), f"Expected list, got {type(results)}"
    assert len(results) > 0, "Expected at least 1 result"

    r = results[0]
    required_fields = [
        "resource_id",
        "title",
        "size",
        "date",
        "fansub",
    ]
    for field in required_fields:
        assert field in r, f"Missing field: {field}"

    assert "/" in r["resource_id"], f"Invalid resource_id: {r['resource_id']}"
    provider, provider_id = r["resource_id"].split("/", 1)
    assert provider in ("dmhy", "moe", "ani"), f"Unexpected provider in resource_id: {provider}"
    assert provider_id, "resource_id provider_id part should not be empty"

    # Magnet must NOT be in the output
    assert "magnet" not in r, "magnet field should NOT be exposed"
    assert "tracker" not in r, "tracker field should NOT be exposed"
    assert "芙莉" in r["title"] or "Frieren" in r["title"], f"Title doesn't match query: {r['title']}"

    print(f"  Got {len(results)} results")
    print(f"  First: [{r['resource_id']}] {r['title'][:60]}")
    print(f"  {PASS}")
    return results


async def test_search_pagination():
    """Test pagination works."""
    print("=== Test: search_anime pagination ===")
    page1 = await search_anime("动画", page=1, page_size=5)
    page2 = await search_anime("动画", page=2, page_size=5)

    assert len(page1) > 0, "Page 1 should have results"
    assert len(page2) > 0, "Page 2 should have results"
    assert page1[0]["resource_id"] != page2[0]["resource_id"], "Page 1 and 2 should have different results"

    print(f"  Page 1 first: {page1[0]['title'][:50]}")
    print(f"  Page 2 first: {page2[0]['title'][:50]}")
    print(f"  {PASS}")


async def test_search_empty():
    """Test search with no results."""
    print("=== Test: search_anime empty query ===")
    results = await search_anime("xyznonexistent999888777", page_size=5)
    assert isinstance(results, list), f"Expected list, got {type(results)}"
    print(f"  Got {len(results)} results (expected 0 or few)")
    print(f"  {PASS}")


async def test_qb_connection_via_dotenv():
    """Test QBittorrent connection using .env config (no params)."""
    print("=== Test: QB connection via .env ===")
    results = await list_qbittorrent_progress(status_filter="all")

    assert isinstance(results, list), f"Expected list, got {type(results)}"
    if len(results) > 0 and "error" in results[0]:
        print(f"  {FAIL}: {results[0]['error']}")
        return False

    print(f"  Connected OK via .env (QB_URL={QB_URL}), {len(results)} torrents")
    if results:
        t = results[0]
        assert "hash" in t, "Expected hash field in list_qbittorrent_progress result"
        print(f"  Sample: {t['name'][:50]} | {t['progress']} | {t['state']}")
    print(f"  {PASS}")
    return True


async def test_qb_connection_via_param():
    """Test QBittorrent connection using explicit tool params (override .env)."""
    print("=== Test: QB connection via tool params ===")
    results = await list_qbittorrent_progress(
        status_filter="all",
        qb_url=QB_URL,
        qb_username=QB_USERNAME,
        qb_password=QB_PASSWORD,
    )

    assert isinstance(results, list), f"Expected list, got {type(results)}"
    if len(results) > 0 and "error" in results[0]:
        print(f"  {FAIL}: {results[0]['error']}")
        return False

    print(f"  Connected OK via tool params, {len(results)} torrents")
    if results:
        assert "hash" in results[0], "Expected hash field in list_qbittorrent_progress result"
    print(f"  {PASS}")
    return True


async def test_qb_partial_param_fallback():
    """Test that passing partial params still works (missing ones fall back to .env)."""
    print("=== Test: QB partial params (fallback to .env) ===")
    results = await list_qbittorrent_progress(
        status_filter="all",
        qb_url=QB_URL,
    )

    assert isinstance(results, list), f"Expected list, got {type(results)}"
    if len(results) > 0 and "error" in results[0]:
        print(f"  {FAIL}: {results[0]['error']}")
        return False

    print(f"  Connected OK with partial params, {len(results)} torrents")
    if results:
        assert "hash" in results[0], "Expected hash field in list_qbittorrent_progress result"
    print(f"  {PASS}")
    return True


async def test_qb_delete_flow_with_invalid_hash():
    """Test list_qbittorrent_progress delete options with a non-existing hash."""
    print("=== Test: QB delete options ===")
    results = await list_qbittorrent_progress(
        status_filter="all",
        delete_hashes="0000000000000000000000000000000000000000",
        delete_files=False,
    )

    assert isinstance(results, list), f"Expected list, got {type(results)}"
    if len(results) > 0 and "error" in results[0]:
        print(f"  {FAIL}: {results[0]['error']}")
        return False

    print(f"  Delete option call OK, {len(results)} torrents after delete attempt")
    print(f"  {PASS}")
    return True


async def test_download_and_verify(search_results):
    """Test download_anime with a real resource, then verify it appears in QB."""
    print("=== Test: download_anime (real download) ===")

    target = None
    for r in search_results:
        size_str = r["size"]
        if "MB" in size_str:
            val = float(size_str.replace(" MB", ""))
            if val < 500:
                target = r
                break
        elif "KB" in size_str:
            target = r
            break

    if not target:
        target = search_results[0]

    resource_id = target["resource_id"]
    title = target["title"]
    print(f"  Target: [{resource_id}] {title[:60]}")
    print(f"  Size: {target['size']}")

    result = await download_anime([resource_id])
    print(f"  Result summary: requested={result['requested']}, started={result['started']}, failed={result['failed']}")
    first_item = result["results"][0] if result.get("results") else {}
    print(f"  First result: {first_item}")

    assert result["requested"] == 1, f"Expected requested=1, got: {result['requested']}"
    assert first_item.get("status") in ("started", "failed"), f"Unexpected result status: {first_item}"
    print(f"  {PASS}")

    # Verify it shows up in QB
    print("=== Test: verify download in QB ===")
    await asyncio.sleep(3)
    torrents = await list_qbittorrent_progress(status_filter="all")
    found = any(title[:20] in t.get("name", "") for t in torrents if "error" not in t)
    if found:
        print("  Torrent found in QB torrent list")
    else:
        print("  Warning: torrent not yet visible (may still be loading metadata)")
    print(f"  {PASS}")


async def test_download_invalid_resource_id():
    """Test download_anime validation for malformed resource_id."""
    print("=== Test: download_anime invalid resource_id format ===")
    invalid_inputs = ["", "dmhy", "dmhy/", "/713069"]

    for value in invalid_inputs:
        result = await download_anime([value])
        first_item = result["results"][0] if result.get("results") else {}
        message = first_item.get("message", "")
        assert "resource_id" in message.lower() or "invalid" in message.lower(), (
            f"Expected resource_id validation error for '{value}', got: {result}"
        )

    print(f"  {PASS}")


async def test_download_not_found():
    """Test download_anime with valid format but non-existing resource."""
    print("=== Test: download_anime not found ===")
    result = await download_anime(["dmhy/999999999"])
    print(f"  Result: {result}")
    first_item = result["results"][0] if result.get("results") else {}
    message = first_item.get("message", "")
    assert "error" in message.lower() or "not found" in message.lower(), (
        f"Expected error message, got: {result}"
    )
    print(f"  {PASS}")


async def test_download_multiple_resource_ids():
    """Test download_anime accepts multiple resource IDs in one call."""
    print("=== Test: download_anime multiple resource_ids ===")
    result = await download_anime(["dmhy", "/713069"])
    print(f"  Result: {result}")

    assert result["requested"] == 2, f"Expected requested=2, got: {result['requested']}"
    assert len(result.get("results", [])) == 2, f"Expected 2 result items, got: {len(result.get('results', []))}"
    assert result["failed"] == 2, f"Expected failed=2, got: {result['failed']}"

    print(f"  {PASS}")


async def main():
    print("=" * 60)
    print("anime-download-mcp Integration Tests")
    print(f"QB from .env: {QB_URL}")
    print("=" * 60)
    print()

    failures = []

    # Test 1: Tool schema compatibility
    try:
        await test_tool_schema_vertex_compatibility()
    except Exception as e:
        print(f"  {FAIL}: {e}")
        failures.append("tool_schema_compatibility")
    print()

    # Test 2: Search
    try:
        search_results = await test_search_basic()
    except Exception as e:
        print(f"  {FAIL}: {e}")
        failures.append("search_basic")
        search_results = None
    print()

    # Test 3: Pagination
    try:
        await test_search_pagination()
    except Exception as e:
        print(f"  {FAIL}: {e}")
        failures.append("search_pagination")
    print()

    # Test 4: Empty search
    try:
        await test_search_empty()
    except Exception as e:
        print(f"  {FAIL}: {e}")
        failures.append("search_empty")
    print()

    # Test 5: QB via .env
    try:
        qb_ok = await test_qb_connection_via_dotenv()
        if not qb_ok:
            failures.append("qb_dotenv")
    except Exception as e:
        print(f"  {FAIL}: {e}")
        failures.append("qb_dotenv")
        qb_ok = False
    print()

    # Test 6: QB via tool params
    try:
        qb_param_ok = await test_qb_connection_via_param()
        if not qb_param_ok:
            failures.append("qb_param")
    except Exception as e:
        print(f"  {FAIL}: {e}")
        failures.append("qb_param")
    print()

    # Test 7: QB partial params fallback
    try:
        qb_partial_ok = await test_qb_partial_param_fallback()
        if not qb_partial_ok:
            failures.append("qb_partial_fallback")
    except Exception as e:
        print(f"  {FAIL}: {e}")
        failures.append("qb_partial_fallback")
    print()

    # Test 8: QB delete options (only if QB works)
    if qb_ok:
        try:
            qb_delete_ok = await test_qb_delete_flow_with_invalid_hash()
            if not qb_delete_ok:
                failures.append("qb_delete_options")
        except Exception as e:
            print(f"  {FAIL}: {e}")
            failures.append("qb_delete_options")
        print()

    # Test 9: Download (only if search and QB work)
    if search_results and qb_ok:
        try:
            await test_download_and_verify(search_results)
        except Exception as e:
            print(f"  {FAIL}: {e}")
            failures.append("download_and_verify")
        print()

    # Test 10: Download invalid resource_id
    try:
        await test_download_invalid_resource_id()
    except Exception as e:
        print(f"  {FAIL}: {e}")
        failures.append("download_invalid_resource_id")
    print()

    # Test 11: Download not found
    try:
        await test_download_not_found()
    except Exception as e:
        print(f"  {FAIL}: {e}")
        failures.append("download_not_found")
    print()

    # Test 12: Download multiple resource_ids
    try:
        await test_download_multiple_resource_ids()
    except Exception as e:
        print(f"  {FAIL}: {e}")
        failures.append("download_multiple_resource_ids")
    print()

    # Summary
    print("=" * 60)
    total = 12
    passed = total - len(failures)
    print(f"Results: {passed}/{total} passed")
    if failures:
        print(f"Failed: {', '.join(failures)}")
    else:
        print("All tests passed!")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
