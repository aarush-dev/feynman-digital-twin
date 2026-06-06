from app.rag.parsers.html import parse_html


def test_html_parser_groups_paragraphs_under_headings():
    html = """
    <html><body>
      <main>
        <h2>The principle of least action</h2>
        <p>Imagine a particle going from point A to point B.</p>
        <p>The action is the integral of L dt along the path.</p>
        <h2>Why it works</h2>
        <p>Stationary phase: most paths cancel out.</p>
      </main>
    </body></html>
    """
    segs = parse_html(html, source_title="lecture")
    assert any(s.section and "least action" in s.section for s in segs)
    assert any("integral of L dt" in s.text for s in segs)
    assert any(s.section and "Why it works" in s.section for s in segs)


def test_html_parser_strips_nav_and_footer():
    html = """
    <html><body>
      <nav>menu</nav>
      <main><p>Real content here.</p></main>
      <footer>copyright</footer>
    </body></html>
    """
    segs = parse_html(html)
    joined = " ".join(s.text for s in segs)
    assert "Real content" in joined
    assert "menu" not in joined
    assert "copyright" not in joined
