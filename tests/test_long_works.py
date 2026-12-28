"""EPUB novels, comics from PDF / EPUB / chapter folders, and working on a part of a long work."""

import io
import json
import zipfile

import pytest
from PIL import Image

from conftest import fake_parts, fill_all
from danmakugen import DanmakuError, generate
from danmakugen.assembler import assemble
from danmakugen.cli import main as cli_main
from danmakugen.exporters import export
from danmakugen.ingest import choose, contents, detect_kind, prepare
from danmakugen.planner import plan
from danmakugen.scenes import merge
from danmakugen.selection import compact, normalize, pick_chapters, pick_pages
from danmakugen.textsrc import chapter_sizes, load_text
from danmakugen.util import read_json, read_jsonl
from test_auto import FakeLLM

CONTAINER = '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/book.opf"/></rootfiles></container>'
LONG = "他把外卖箱往剑上一搁，叹了口气，说这单要是再超时，掌门就得亲自下山道歉了。"


def picture(color=(200, 60, 60), size=(400, 600)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return out.getvalue()


def make_epub(path, docs, *, title="剑与外卖", nav=None, ncx=None, extra=None):
    """docs: [(name, body html)]; nav: inner html of the toc; ncx: navPoints xml; extra: other files of the archive."""
    items = "".join(f'<item id="d{i}" href="{n}" media-type="application/xhtml+xml"/>' for i, (n, _) in enumerate(docs))
    if nav is not None:
        items += '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    if ncx is not None:
        items += '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
    spine = "".join(f'<itemref idref="d{i}"/>' for i in range(len(docs)))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/book.opf", f'<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>{title}</dc:title></metadata>'
                                     f'<manifest>{items}</manifest><spine{" toc=" + chr(34) + "ncx" + chr(34) if ncx is not None else ""}>{spine}</spine></package>')
        for name, body in docs:
            z.writestr(f"OEBPS/{name}", f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title/></head><body>{body}</body></html>')
        if nav is not None:
            z.writestr("OEBPS/nav.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc">{nav}</nav></body></html>')
        if ncx is not None:
            z.writestr("OEBPS/toc.ncx", f'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>{ncx}</navMap></ncx>')
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return path


@pytest.fixture
def epub_novel(tmp_path):
    docs = [
        ("cover.xhtml", '<img src="cover.jpg" alt=""/>'),
        ("copyright.xhtml", "<h1>版权信息</h1><p>某某出版社，定价四十二元。</p>"),
        ("contents.xhtml", "<h1>目录</h1>" + "".join(f'<p><a href="c{i}.xhtml">第{n}章</a></p>' for i, n in enumerate("一二三四五六", 1))),
        ("v1.xhtml", "<h1>第一卷 下山</h1>"),
        ("c1.xhtml", f'<h2>第一章 踹下飞剑</h2><p>林小满<ruby>御<rt>yù</rt></ruby>剑送餐。<a epub:type="noteref" href="#n1">[1]</a></p><p>{LONG}</p><p>* * *</p>'
                     '<aside epub:type="footnote" id="n1"><p>御剑：踩着剑飞。</p></aside>'),
        ("c2.xhtml", f"<h2>第二章 麻辣香锅</h2><p>第一行<br/>第二行</p><p>……</p><p>————</p><p>{LONG}</p>"),
        ("c3.xhtml", f'<h2>第三章 天雷滚滚</h2><p>雷来了。</p><span epub:type="pagebreak">37</span><p>{LONG * 14}</p>'),
        ("c4.xhtml", "<h2>第四章 五星好评</h2><p>好评到手。</p>"),
    ]
    nav = ('<ol><li><a href="copyright.xhtml">版权信息</a></li><li><a href="v1.xhtml">第一卷 下山</a><ol><li><a href="c1.xhtml">第一章 踹下飞剑</a></li>'
           '<li><a href="c2.xhtml">第二章 麻辣香锅</a></li></ol></li><li><a href="c3.xhtml">第三章 天雷滚滚</a></li><li><a href="c4.xhtml">第四章 五星好评</a></li></ol>')
    return make_epub(tmp_path / "剑与外卖.epub", docs, nav=nav, extra={"OEBPS/cover.jpg": picture()})


# -------------------------------------------------------------- epub novels

def test_epub_novel_chapters_and_clean_text(epub_novel):
    assert detect_kind(epub_novel) == "text"
    doc = load_text(epub_novel)
    assert doc["title"] == "剑与外卖"
    assert [(c["title"], c["size"] > 0) for c in chapter_sizes(doc)] == [
        ("第一卷 下山", False), ("第一章 踹下飞剑", True), ("第二章 麻辣香锅", True), ("第三章 天雷滚滚", True), ("第四章 五星好评", True)]
    texts = [p["text"] for p in doc["paragraphs"]]
    assert texts[0] == "林小满御剑送餐。" and texts[1] == LONG  # no ruby, no footnote mark
    assert texts[2:5] == ["第一行", "第二行", "……"]
    assert not any(bad in "".join(texts) for bad in ("出版社", "37", "踩着剑飞", "第一章", "* *"))
    assert set(doc["skipped"]) == {"版权信息", "目录"}
    assert [p["idx"] for p in doc["paragraphs"]] == list(range(1, len(texts) + 1))
    assert max(len(t) for t in texts) <= 400  # long paragraphs are cut like those of a .txt
    for c in doc["chapters"][1:]:
        assert doc["paragraphs"][c["start"] - 1]["chapter"] == doc["chapters"].index(c)


def test_epub_chapters_inside_one_document(tmp_path):
    body = f'<h1>剑与外卖</h1><p>作者：某人</p><h2 id="a">壹</h2><p>甲。{LONG}</p><h2 id="b">贰</h2><p>乙。</p>'
    point = '<navPoint><navLabel><text>{}</text></navLabel><content src="all.xhtml#{}"/></navPoint>'
    doc = load_text(make_epub(tmp_path / "a.epub", [("all.xhtml", body)], ncx=point.format("壹", "a") + point.format("贰", "b")))
    assert [(c["title"], c["start"], c["end"]) for c in doc["chapters"]] == [("壹", 1, 1), ("贰", 2, 2)]
    assert doc["skipped"] == ["正文之前"]  # a line or two before the first chapter


def test_epub_with_a_coarse_contents_page_uses_the_chapter_lines(tmp_path):
    body = "".join(f"<p>第{n}回　　風起　雲湧</p>\n<p>話說天下大勢，\n分久必合，\n合久必分。\n　　且說第一回中之事，暫且不表。</p>" for n in "一二三四")
    doc = load_text(make_epub(tmp_path / "b.epub", [("all.xhtml", body)], nav='<ol><li><a href="all.xhtml">正文</a></li></ol>'))
    assert [c["title"] for c in doc["chapters"]] == [f"第{n}回 風起 雲湧" for n in "一二三四"]
    assert [p["text"] for p in doc["paragraphs"][:2]] == ["話說天下大勢，分久必合，合久必分。", "且說第一回中之事，暫且不表。"]


def test_epub_without_any_chapter(tmp_path):
    doc = load_text(make_epub(tmp_path / "c.epub", [("a.xhtml", "<p>One line\nwraps here.</p><p>Two.</p>")], title="Short"))
    assert [c["title"] for c in doc["chapters"]] == ["Short"] and doc["paragraphs"][0]["text"] == "One line wraps here."


def test_protected_and_broken_epubs_are_refused(tmp_path):
    def with_method(name, algorithm):
        xml = (f'<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#">'
               f'<EncryptionMethod Algorithm="{algorithm}"/></EncryptedData></encryption>')
        return make_epub(tmp_path / name, [("a.xhtml", "<p>正文。</p>")], extra={"META-INF/encryption.xml": xml})

    with pytest.raises(DanmakuError, match="DRM"):
        load_text(with_method("drm.epub", "http://www.w3.org/2001/04/xmlenc#aes256-cbc"))
    assert load_text(with_method("font.epub", "http://www.idpf.org/2008/embedding"))["chars"] == 3  # only the font is scrambled
    fake = tmp_path / "fake.epub"
    fake.write_text("not a zip", encoding="utf-8")
    with pytest.raises(DanmakuError, match="打不开"):
        prepare(fake)
    assert not (tmp_path / "fake.danmaku").exists()


def test_txt_lines_that_only_look_like_chapters(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("第一章 开始\n第一回合他就输了\n前言戏之耳，何必当真\n第二章 继续\n好。\n后记\n谢谢。\n", encoding="utf-8")
    assert [c["title"] for c in load_text(f)["chapters"]] == ["第一章 开始", "第二章 继续", "后记"]


# ---------------------------------------------------------------- selection

CHAPTERS = [{"title": t, "size": n} for t, n in (("序章", 9), ("第一卷 风", 0), ("第一章 起", 9), ("第二章 承", 9), ("第十一章 转", 9), ("第十二章 合", 9), ("番外 到此一游", 9))]


@pytest.mark.parametrize("spec, numbers", [
    ("3-5,7", [3, 4, 5, 7]), ("6-", [6, 7]), ("-2", [1, 2]), ([1, "3"], [1, 3]), ("3，4、5", [3, 4, 5]), (4, [4]), ("5-99", [5, 6, 7]),
    ("第1章", [3]), ("第 12 章", [6]), ("第一章-第十一章", [3, 4, 5]), ("第2章到第12章", [4, 5, 6]), ("番外到此一游", [7]), ("序章,转", [1, 5]),
])
def test_pick_chapters(spec, numbers):
    assert pick_chapters(spec, CHAPTERS) == numbers


@pytest.mark.parametrize("spec, message", [("9", "一共 7 章"), ("5-3", "没有第"), ("第九章", "chapters 命令"), ("章", "都叫"), (" , ", "是空的"), ("第十二章-第一章", "找不到")])
def test_pick_chapters_explains_mistakes(spec, message):
    with pytest.raises(DanmakuError, match=message):
        pick_chapters(spec, CHAPTERS)


def test_numbers_and_names():
    assert pick_pages("10-12,第3页,p5", 20) == [3, 5, 10, 11, 12]
    with pytest.raises(DanmakuError):
        pick_pages("封面", 20)
    assert [normalize(t) for t in ("第一百零三章", "第１２回", "第二〇回", "第001话", "第两千章", "第一万零五章")] == ["第103章", "第12回", "第20回", "第1话", "第2000章", "第10005章"]
    assert compact([3, 4, 5, 8]) == "3-5_8" and len(compact(list(range(1, 200, 2)))) <= 40
    assert compact([1, *range(3, 100, 2), 200]) != compact([1, *range(4, 101, 2), 200])


def test_part_of_a_novel_end_to_end(epub_novel):
    whole = load_text(epub_novel)
    prep = prepare(epub_novel, chapters="第二章,第四章")
    work = epub_novel.parent / "剑与外卖.ch3_5.danmaku"
    assert prep["workDir"] == str(work.resolve()) and prep["selected"] == ["3 第二章 麻辣香锅", "5 第四章 五星好评"]
    pack = (work / "understand" / "pack-01.md").read_text(encoding="utf-8")
    assert "只做其中 2 章" in pack and "【第四章 五星好评】" in pack and "天雷" not in pack
    fake_parts(work)
    merge(work)
    plan(work, density="flood", seed=2)
    fill_all(work)
    assemble(work)
    files = export(work, "json,html")["files"]
    where = read_json(files["positions"])
    assert [(c["no"], c["start"], c["end"]) for c in where["chapters"]] == [(3, 1, 4), (5, 5, 5)]
    paras = read_json(work / "text.json")["paragraphs"]
    for c in where["chapters"]:  # t → the paragraph of the whole book
        for n in range(c["start"], c["end"] + 1):
            assert paras[n - 1]["text"] == whole["paragraphs"][c["source_start"] + n - c["start"] - 1]["text"]
    assert {r["t"] for r in read_jsonl(work / "danmaku.jsonl")} <= {1, 2, 3, 4, 5}


def test_a_work_folder_never_mixes_two_parts(epub_novel, tmp_path):
    out = tmp_path / "w"
    prepare(epub_novel, out, chapters="2")
    fake_parts(out)
    prepare(epub_novel, out, chapters="第一章")  # the same part under another name: notes stay
    assert (out / "scenes" / "part-01.json").exists()
    for other in ({"chapters": "3"}, {}):
        with pytest.raises(DanmakuError, match="另一部分"):
            prepare(epub_novel, out, **other)
    assert (out / "scenes" / "part-01.json").exists()
    prepare(epub_novel, out, chapters="3", force=True)
    assert not (out / "scenes" / "part-01.json").exists()


def test_generate_keeps_every_part_in_its_own_folder(epub_novel):
    llm = FakeLLM(vision=False)

    def understood():
        return sum(1 for system, _ in llm.calls if "作品理解" in system)

    a = generate(epub_novel, llm=llm, chapters="2", density="dense", refresh_memes=False, formats="json")
    b = generate(epub_novel, llm=llm, chapters="3-4", density="dense", refresh_memes=False, formats="json")
    assert a.work_dir.name == "剑与外卖.ch2.danmaku" and b.work_dir.name == "剑与外卖.ch3-4.danmaku" and "positions" in a.files
    n = understood()
    generate(epub_novel, llm=llm, chapters="第一章", density="normal", refresh_memes=False, formats="json")
    assert understood() == n  # already understood


def test_chapters_command(epub_novel, novel, sample_video, capsys):
    def run(*args):
        code = cli_main(list(args))
        return code, json.loads(capsys.readouterr().out)

    code, out = run("chapters", str(epub_novel))
    assert code == 0 and out["count"] == 5 and out["chapters"][1].startswith("2 第一章 踹下飞剑（") and "目录" in out["skipped"]
    assert run("chapters", str(epub_novel), "--limit", "2")[1]["more"].startswith("还有 3 章")
    assert run("chapters", str(epub_novel), "--find", "第3章")[1]["chapters"][0].startswith("4 第三章")
    assert run("chapters", str(novel))[1]["count"] == 2
    code, out = run("chapters", str(sample_video))
    assert code == 1 and "视频没有章节" in out["error"]
    code, out = run("prepare", str(sample_video), "--chapters", "2")
    assert code == 1 and "视频没有章节" in out["error"]
    code, out = run("prepare", str(novel), "--pages", "2")
    assert code == 1 and "小说用 --chapters" in out["error"]


def test_a_very_long_novel_suggests_a_part(tmp_path):
    f = tmp_path / "long.txt"
    f.write_text("\n".join(f"第{i}章 又一天\n{LONG * 9}" for i in range(1, 31)), encoding="utf-8")
    assert "hint" not in prepare(f)
    assert "--chapters" in prepare(f, tmp_path / "w2", pack_chars=300)["hint"]


# ------------------------------------------------------------------- comics

def save_pages(folder, count, start=1):
    folder.mkdir(parents=True)
    for i in range(start, start + count):
        (folder / f"{i}.jpg").write_bytes(picture((i * 9 % 255, 80, 120)))


def test_comic_folder_with_chapter_folders(tmp_path):
    src = tmp_path / "comic"
    save_pages(src / "第2话 追", 2)
    save_pages(src / "第10话 逃", 3)
    save_pages(src / "第1话 遇", 2)
    save_pages(src / "comic.danmaku" / "pages", 2)  # an old work folder is not part of the comic
    assert detect_kind(src) == "comic"
    assert [(c["title"], c["size"]) for c in contents(src)["chapters"]] == [("第1话 遇", 2), ("第2话 追", 2), ("第10话 逃", 3)]
    prep = prepare(src, chapters="第十话")
    work = tmp_path / "comic.ch3.danmaku"
    man = read_json(work / "manifest.json")
    assert prep["pages"] == 3 and [p["source_page"] for p in man["pages"]] == [5, 6, 7]
    assert "【第10话 逃】" in (work / "understand" / "pack-01.md").read_text(encoding="utf-8")
    fake_parts(work)
    merge(work)
    plan(work, density="dense", seed=1)
    fill_all(work)
    assemble(work)
    files = export(work, "json,shots,html")["files"]
    where = read_json(files["positions"])
    assert where["pages"][0] == {"page": 1, "source_page": 5, "source": "1.jpg"} and where["chapters"][0]["source_start"] == 5
    assert (work / "out" / "shots" / "shot-01.jpg").exists() and "原第" in (work / "out" / "report.html").read_text(encoding="utf-8")


def test_cbz_by_page_and_without_mac_leftovers(tmp_path):
    src = tmp_path / "vol1.cbz"
    with zipfile.ZipFile(src, "w") as z:
        for i in range(1, 13):
            z.writestr(f"{i}.jpg", picture())
            z.writestr(f"__MACOSX/._{i}.jpg", b"junk")
    assert contents(src)["total"] == 12
    prep = prepare(src, pages="2,10-11")
    assert prep["pages"] == 3 and prep["workDir"].endswith("vol1.p2_10-11.danmaku") and prep["selected"] == ["原第 2 页", "原第 10 页", "原第 11 页"]
    assert [p["source"] for p in read_json(tmp_path / "vol1.p2_10-11.danmaku" / "manifest.json")["pages"]] == ["2.jpg", "10.jpg", "11.jpg"]
    assert not (tmp_path / "vol1.p2_10-11.danmaku" / "_archive").exists()
    with pytest.raises(DanmakuError, match="--pages"):
        prepare(src, chapters="1")
    with pytest.raises(DanmakuError, match="只能用一个"):
        choose(src, chapters="1", pages="1")


def test_picture_epub_is_a_comic(tmp_path):
    docs = [(f"p{i}.xhtml", f'<div><svg xmlns:xlink="http://www.w3.org/1999/xlink"><image xlink:href="i/{i}.jpg"/></svg></div>' if i % 2 else f'<img src="i/{i}.jpg" alt=""/>') for i in range(1, 7)]
    docs.append(("about.xhtml", "<p>制作：某某汉化组。</p>"))
    extra = {f"OEBPS/i/{i}.jpg": picture() for i in range(1, 7)}
    nav = '<ol><li><a href="p1.xhtml">第1话</a></li><li><a href="p4.xhtml">第2话</a></li></ol>'
    src = make_epub(tmp_path / "m.epub", docs, title="汤圆侦探", nav=nav, extra=extra)
    assert detect_kind(src) == "comic"
    prep = prepare(src, chapters="2")
    assert prep["title"] == "汤圆侦探" and prep["pages"] == 3 and prep["selected"] == ["2 第2话"]


def make_pdf(path, pages, bookmarks=()):
    """A small PDF by hand. pages: text of each page; bookmarks: (title, page index)."""
    objs = {1: "<< /Type /Catalog /Pages 2 0 R /Outlines 4 0 R >>", 3: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    kids = []
    for i, text in enumerate(pages):
        page, stream = 10 + 2 * i, 11 + 2 * i
        kids.append(f"{page} 0 R")
        ops = "BT /F1 8 Tf 40 760 Td 10 TL " + " ".join(f"({text[k:k + 90]}) Tj T*" for k in range(0, len(text), 90)) + " ET 0.8 0.2 0.2 rg 100 100 200 300 re f"
        objs[page] = f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {stream} 0 R /Resources << /Font << /F1 3 0 R >> >> >>"
        objs[stream] = f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream"
    objs[2] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    first = 500
    objs[4] = f"<< /Type /Outlines /First {first} 0 R /Last {first + len(bookmarks) - 1} 0 R /Count {len(bookmarks)} >>" if bookmarks else "<< /Type /Outlines /Count 0 >>"
    for k, (title, index) in enumerate(bookmarks):
        link = (f" /Next {first + k + 1} 0 R" if k + 1 < len(bookmarks) else "") + (f" /Prev {first + k - 1} 0 R" if k else "")
        objs[first + k] = f"<< /Title ({title}) /Parent 4 0 R /Dest [{10 + 2 * index} 0 R /Fit]{link} >>"
    data, offsets = "%PDF-1.4\n", {}
    for n in sorted(objs):
        offsets[n] = len(data)
        data += f"{n} 0 obj\n{objs[n]}\nendobj\n"
    start = len(data)
    data += "xref\n0 1\n0000000000 65535 f \n" + "".join(f"{n} 1\n{offsets[n]:010d} 00000 n \n" for n in sorted(objs))
    data += f"trailer\n<< /Size {max(objs) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n"
    path.write_bytes(data.encode("latin-1"))
    return path


def test_comic_from_pdf(tmp_path):
    pytest.importorskip("pypdfium2")
    src = make_pdf(tmp_path / "vol.pdf", ["POW!"] * 6, bookmarks=[("Chapter 1", 0), ("Chapter 2", 3)])
    assert detect_kind(src) == "comic"
    assert [(c["title"], c["size"]) for c in contents(src)["chapters"]] == [("Chapter 1", 3), ("Chapter 2", 3)]
    prep = prepare(src, chapters="Chapter 2")
    man = read_json(tmp_path / "vol.ch2.danmaku" / "manifest.json")
    assert prep["pages"] == 3 and [p["source_page"] for p in man["pages"]] == [4, 5, 6] and man["pages"][0]["width"] == 1080
    with Image.open(tmp_path / "vol.ch2.danmaku" / man["pages"][0]["file"]) as im:
        r, g, _ = im.getpixel((im.width // 3, int(im.height * 0.7)))
        assert r > 180 and g < 90  # the red box was drawn


def test_text_pdf_is_not_taken_for_a_comic(tmp_path):
    pytest.importorskip("pypdfium2")
    src = make_pdf(tmp_path / "novel.pdf", ["It was a dark and stormy night. " * 40] * 3)
    with pytest.raises(DanmakuError, match="文字版 PDF"):
        prepare(src)
    assert prepare(src, kind="comic")["pages"] == 3
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 nothing")
    with pytest.raises(DanmakuError, match="打不开"):
        prepare(broken)


@pytest.mark.parametrize("name, hint", [("a.mobi", "Calibre"), ("a.cbr", "解压"), ("a.xyz", "不支持")])
def test_other_formats_get_a_hint(tmp_path, name, hint):
    f = tmp_path / name
    f.write_bytes(b"x")
    with pytest.raises(DanmakuError, match=hint):
        prepare(f)
