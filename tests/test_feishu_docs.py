"""feishu_docs 无网络单测：链接解析、单元格扁平化、行转 sheet。"""

from fs_agent_v2.feishu_docs import DOC_LINK_PATTERN, _cell, _rows_to_sheet


def test_link_patterns():
    urls = {
        "https://abc.feishu.cn/docx/AbCdEf123?s=1": ("docx", "AbCdEf123"),
        "https://x.larkoffice.com/sheets/ShEeT999": ("sheets", "ShEeT999"),
        "https://o.feishu.cn/base/BaSe000?table=tblX": ("base", "BaSe000"),
        "https://co.feishu.cn/wiki/WiKi777": ("wiki", "WiKi777"),
    }
    for url, (_, token) in urls.items():
        m = DOC_LINK_PATTERN.search(url)
        assert m, url
        assert m.group(1) == token, url
    assert not DOC_LINK_PATTERN.search("https://github.com/a/b")


def test_cell_flatten():
    assert _cell(None) == ""
    assert _cell(3) == "3"
    assert _cell(True) == "TRUE"
    assert _cell({"text": "=SUM(A1)", "value": 4}) == "=SUM(A1)"
    assert _cell([{"text": "a"}, "b"]) == "a;b"


def test_rows_to_sheet(tmp_path):
    from openpyxl import load_workbook

    p = tmp_path / "t.xlsx"
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    _rows_to_sheet(wb, "需求/表:A", [["TSR", 1], ["X", None]])
    wb.save(p)
    ws = load_workbook(p).active
    assert ws.title.startswith("需求_表_")
    assert ws["A1"].value == "TSR" and ws["B1"].value == "1" and ws["B2"].value is None
