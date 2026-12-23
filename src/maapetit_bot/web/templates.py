"""从包内静态文件组装单页，保留原有模板接口，不增加网络请求。"""
from pathlib import Path

_STATIC = Path(__file__).resolve().with_name("static")


def _read(filename: str) -> str:
    return (_STATIC / filename).read_text(encoding="utf-8")


def _page(name: str) -> str:
    return _read(name + ".html").replace("__SCRIPT__", _read(name + ".js"))


BASE_CSS = _read("base.css")
CONSOLE_HTML = _page("console")
WIZARD_HTML = _page("wizard")
