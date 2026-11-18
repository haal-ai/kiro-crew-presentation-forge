"""Regression: Mermaid CDN must never throw when the script fails to load."""

from render_html import assert_cdn_script_guards, sanitize_cdn_script_guards


UNGUARDED = """
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<script>
mermaid.initialize({ startOnLoad: true, theme: 'base' });
</script>
<script>
    if (unrendered.length) {
      try { mermaid.run({ nodes: unrendered }); } catch(e) {}
    }
</script>
"""


def test_sanitize_wraps_initialize_and_run():
    fixed = sanitize_cdn_script_guards(UNGUARDED)
    assert_cdn_script_guards(fixed)
    assert "if (typeof mermaid !== 'undefined')" in fixed
    assert "unrendered.length && typeof mermaid !== 'undefined'" in fixed


def test_sanitize_is_idempotent():
    once = sanitize_cdn_script_guards(UNGUARDED)
    twice = sanitize_cdn_script_guards(once)
    assert once.count("if (typeof mermaid !== 'undefined')") == twice.count(
        "if (typeof mermaid !== 'undefined')"
    )
    assert_cdn_script_guards(twice)


def test_assert_rejects_unguarded():
    try:
        assert_cdn_script_guards(UNGUARDED)
    except RuntimeError as e:
        assert "Unguarded mermaid.initialize" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


if __name__ == "__main__":
    test_sanitize_wraps_initialize_and_run()
    test_sanitize_is_idempotent()
    test_assert_rejects_unguarded()
    print("cdn guard tests OK")
