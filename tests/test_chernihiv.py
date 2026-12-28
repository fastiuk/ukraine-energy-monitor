"""Chernihivoblenergo: the pictures and the text changes of its Telegram channel (real ones, 26–28.12.2026)."""

import asyncio
import io
import re
from datetime import date, datetime, timedelta

import pytest
from conftest import FIXTURES, FakeHttp, fixture_text, kyiv, spans
from PIL import Image, ImageDraw, ImageFilter

from ua_outages.http import FetchError
from ua_outages.models import KYIV
from ua_outages.providers import chernihiv
from ua_outages.providers._chernihiv_image import GROUPS, find_tiles, parse_image
from ua_outages.providers.base import SourceFormatError

DEC26, DEC28 = date(2026, 12, 26), date(2026, 12, 28)
CHANNEL = fixture_text("chernihiv_tg_2026-12-28.html")


def jpeg(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


#: The evening before; on the day at 09:47, marked «ОНОВЛЕНИЙ»; one with queues without outages.
FIRST, UPDATED, QUIET = (
    jpeg(f"chernihiv_{name}.jpg") for name in ("2026-12-28", "2026-12-28_new", "2026-12-26")
)


def edited(picture: bytes, edit, quality: int = 92) -> bytes:
    image = Image.open(io.BytesIO(picture)).convert("RGB")
    image = edit(image) or image
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return out.getvalue()


def text(hours: list[tuple[int, int]] | None) -> str | None:
    if hours is None:
        return None
    return " ".join(f"{a // 60:02}:{a % 60:02}-{b // 60:02}:{b % 60:02}" for a, b in hours)


def pairs(*rows: str) -> dict[str, str]:
    """The same hours for both subqueues of each queue, as on most days."""
    return {f"{queue}.{sub}": row for queue, row in enumerate(rows, 1) for sub in (1, 2)}


def test_pictures():
    assert {g: text(h) for g, h in parse_image(FIRST, DEC28).items()} == pairs(
        "16:00-20:00", "13:30-17:00", "07:00-10:00", "17:00-20:30", "10:00-13:30", "20:30-24:00"
    )
    assert {g: text(h) for g, h in parse_image(UPDATED, DEC28).items()} == pairs(
        "01:00-04:00 07:00-12:00 16:00-21:30",
        "01:00-04:00 07:00-10:00 13:30-17:00 21:30-24:00",
        "01:00-04:00 07:00-10:00 15:00-20:30",
        "04:00-07:00 10:00-13:30 17:00-21:30",
        "04:00-07:00 10:00-15:00 21:30-24:00",
        "04:00-07:00 12:00-16:00 20:30-24:00",
    )
    # «ВІДКЛЮЧЕНЬ НЕ ПРОГНОЗУЄТЬСЯ» is no outages, not an unread queue; 18:00 is not 16:00.
    assert {g: text(h) for g, h in parse_image(QUIET, DEC26).items()} == pairs(
        "", "", "", "", "18:00-20:00", "15:00-18:00"
    )


def test_picture_of_another_day():
    with pytest.raises(SourceFormatError, match=r"for 28\.12\.2026, the post for 27\.12\.2026"):
        parse_image(FIRST, date(2026, 12, 27))


def test_doubtful_queues_are_unknown():
    x, y = find_tiles(Image.open(io.BytesIO(FIRST)).convert("RGB"))[GROUPS.index("3.1")]
    line = (x + 28, y + 62, x + 118, y + 82)

    def read(edit) -> dict[str, str | None]:
        return {g: text(h) for g, h in parse_image(edited(FIRST, edit), DEC28).items()}

    def paint(box, color=(255, 199, 156)):
        return lambda image: ImageDraw.Draw(image).rectangle(box, fill=color)

    def label(image):
        other = image.crop((x + 152, y + 2, x + 152 + 110, y + 34))  # the next tile's, 3.2
        image.paste(other, (x + 1, y + 2))

    def early_end(image):  # «07:00 - 10:00» over «07:00 - 10:00» of the line below: they overlap
        image.paste(image.crop((x + 2, line[1], x + 130, line[3])), (x + 2, line[3] + 6))

    for edit in (
        paint(line),  # no hours at all
        paint((x + 28, y + 62, x + 60, y + 82)),  # half of them
        paint((x + 49, y + 62, x + 56, y + 82), "black"),  # a digit blacked out
        label,
        early_end,
    ):
        seen = read(edit)
        assert seen.pop("3.1") is None
        assert None not in seen.values()  # the others are read all the same


@pytest.mark.parametrize("quality, blur", [(50, 0), (85, 0.6), (30, 0.4)])
def test_worse_pictures_give_no_wrong_hours(quality, blur):
    good = parse_image(UPDATED, DEC28)
    try:
        seen = parse_image(edited(UPDATED, lambda im: im.filter(ImageFilter.GaussianBlur(blur)), quality), DEC28)
    except SourceFormatError:
        return
    assert all(hours is None or hours == good[group] for group, hours in seen.items())


def test_hostile_pictures():
    def saved(image: Image.Image, kind: str = "JPEG") -> bytes:
        out = io.BytesIO()
        image.save(out, kind)
        return out.getvalue()

    def no_tile(image):
        ImageDraw.Draw(image).rectangle((0, 330, 471, 480), fill="white")

    def no_date(image):
        ImageDraw.Draw(image).rectangle((150, 44, 322, 80), fill="white")

    for picture, error in [
        (b"", "not a readable JPEG"),
        (b"\xff\xd8\xff\xe0" + b"\x00" * 100, "not a readable JPEG"),
        (FIRST[:20_000], "not a readable JPEG"),
        (saved(Image.new("RGB", (471, 800), "white"), "PNG"), "not a readable JPEG"),
        (saved(Image.new("RGB", (800, 420), "white")), "image is 800×420"),
        (saved(Image.new("RGB", (6000, 6000), "white")), "image is 6000×6000"),
        (b"\xff" * (3 * 1024 * 1024), "over"),
        (saved(Image.new("RGB", (471, 800), "white")), "date is not readable"),
        (saved(Image.new("RGB", (471, 800), "black")), "date is not readable"),
        (edited(FIRST, no_date), "date is not readable"),
        (edited(FIRST, no_tile), "no four rows of three tiles"),
    ]:
        with pytest.raises(SourceFormatError, match=error):
            parse_image(picture, DEC28)


# --- The channel ---------------------------------------------------------------------------


def until(number: int) -> str:
    """The channel as it was right after a post."""
    return re.sub(
        r'<div class="tgme_widget_message_wrap.*?data-post="chernigivoblenergo/(\d+)".*?</time></div></div>\n?',
        lambda m: m[0] if int(m[1]) <= number else "",
        CHANNEL,
        flags=re.DOTALL,
    )


def pictures(markup: str = CHANNEL) -> dict[int, str]:
    return {post.number: post.picture for post in chernihiv.parse_channel(markup).posts if post.picture}


def routes(markup: str) -> dict:
    urls = pictures()
    # The 27th's is another day's picture here: it does not get in the 28th's way.
    return {"/s/chernigivoblenergo": markup, urls[5953]: QUIET, urls[5954]: FIRST, urls[5963]: UPDATED}


def fetch(source, http, now=kyiv(DEC28, 10)):
    return asyncio.run(source.fetch(http, now))


def test_changes_are_applied_to_the_table():
    source = chernihiv.Chernihiv()
    s = fetch(source, FakeHttp(routes(until(5954))), kyiv(DEC28 - timedelta(days=1), 22))[DEC28]
    assert not s.unknown and spans(s, "3.1") == [("07:00", "10:00", False)]
    assert s.updated_at == datetime(2026, 12, 27, 21, 0, 36, tzinfo=KYIV)
    assert s.image_url == "https://t.me/chernigivoblenergo/5954"

    # At night two posts add outages in words («З 01:00 до 04:00 додатково відключається черги …»).
    s = fetch(source, FakeHttp(routes(until(5956))))[DEC28]
    assert not s.unknown and s.image_url.endswith("/5954")
    assert spans(s, "1.1") == [("01:00", "04:00", False), ("07:00", "10:00", False), ("16:00", "20:00", False)]
    assert spans(s, "3.2") == [("01:00", "04:00", False), ("07:00", "10:00", False)]
    assert spans(s, "6.2") == [("04:00", "07:00", False), ("20:30", "24:00", False)]
    night = s

    # The next table replaces both, and has the same outages for the hours that have passed.
    s = fetch(source, FakeHttp(routes(CHANNEL)))[DEC28]
    assert not s.unknown and s.image_url.endswith("/5963")
    assert spans(s, "1.1") == [("01:00", "04:00", False), ("07:00", "12:00", False), ("16:00", "21:30", False)]
    for group in GROUPS:
        before = [[span[0] for span in spans(day, group) if span[0] < "09:47"] for day in (night, s)]
        assert before[0] == before[1]


def test_a_picture_is_read_once():
    source, http = chernihiv.Chernihiv(), FakeHttp(routes(CHANNEL))
    assert fetch(source, http) == fetch(source, http)
    assert [call.url for call in http.calls].count(pictures()[5963]) == 1
    # Older tables of the day and the banners are not downloaded at all.
    assert {call.url for call in http.calls} == {chernihiv.URL, pictures()[5963]}


def test_an_unreadable_picture_leaves_the_link():
    http = FakeHttp(routes(CHANNEL) | {pictures()[5963]: QUIET})  # the picture of another day
    s = fetch(chernihiv.Chernihiv(), http)[DEC28]
    assert not s.groups and set(s.unknown.values()) == {chernihiv.ON_PICTURE} and s.image_url.endswith("/5963")


def test_a_failed_download_is_a_failure():
    # Not "unknown": subscribers would get it as a change, and the last good hours would be lost.
    http = FakeHttp({"/s/chernigivoblenergo": CHANNEL})
    with pytest.raises(FetchError):
        fetch(chernihiv.Chernihiv(), http)


def test_todays_table_on_the_page_before():
    def answer(call):
        return CHANNEL if call.params.get("before") == "5955" else recent

    recent = re.sub(r'<div class="tgme_widget_message_wrap[^\n]*chernigivoblenergo/(?:5953|5954|5963)"[^\n]*\n', "", CHANNEL)
    http = FakeHttp(routes(CHANNEL) | {"/s/chernigivoblenergo": answer})
    s = fetch(chernihiv.Chernihiv(), http)[DEC28]
    assert not s.unknown and {"before": "5955"} in [call.params for call in http.calls]


def table(**hours: str) -> dict[str, list[tuple[int, int]] | None]:
    """A table by queue («q1_2»), with 08:00–12:00 and 16:00–20:00 for the rest."""
    read: dict = dict.fromkeys(GROUPS, [(480, 720), (960, 1200)])
    for name, value in hours.items():
        read[name[1:].replace("_", ".")] = [
            tuple(int(t[:2]) * 60 + int(t[3:]) for t in part.split("-")) for part in value.split()
        ]
    return read


def changed(*posts: tuple[str, str], **hours: str):
    """The 16th and the 17th of December after posts of (what follows «на», lines), at 21:00 on the 16th."""
    items = [(1, "15 грудня в області діятиме Графік"), (2, "16 грудня в області діятиме Графік"), (3, "17 грудня в області діятиме Графік")]
    items += [
        (n, f"маємо зміни у Графіку погодинних відключень (ГПВ) на {days} ☝️ .<br/>{lines}")
        for n, (days, lines) in enumerate(posts, 4)
    ]
    body = "".join(
        f'<div class="tgme_widget_message" data-post="chernigivoblenergo/{n}"><div class="tgme_widget_message_text">'
        f'{words}</div><time datetime="2026-12-16T19:00:00+00:00"></time></div>'
        for n, words in items
    )
    page = chernihiv.parse_channel(f'<section class="tgme_channel_history">{body}</section>')
    days = chernihiv.build(page.posts, {2: table(**hours), 3: table(**hours)})
    return days[date(2026, 12, 16)], days[date(2026, 12, 17)]


def brief(schedule, group: str) -> str | None:
    if group not in schedule.groups:
        return None
    return " ".join(f"{a}-{b}{'?' if maybe else ''}" for a, b, maybe in spans(schedule, group))


@pytest.mark.parametrize(
    "line, expected",
    [
        ("З 13:00 до 15:00 додатково відключається черга 1/1", "08:00-12:00 13:00-15:00 16:00-20:00"),
        ("З 12:00 до 16:00 додатково відключаються черги 1/1 та 2/2", "08:00-20:00"),
        ("З 22:00 до 00:00 додатково відключаються черга 1/1.", "08:00-12:00 16:00-20:00 22:00-24:00"),
        ("З 14:30 починається відключення для черги 1/1.", "08:00-12:00 14:30-20:00"),
        ("З 7:40 починається відключаюення для черги 1/1", "07:40-12:00 16:00-20:00"),  # as they wrote it
        ("З 23:30 відключаються черги 1/1 та 4/2.", "08:00-12:00 16:00-20:00 23:30-24:00"),
        ("З 16:00 починається відключення для черги 1/1.", "08:00-12:00 16:00-20:00"),
        ("До 14:00 продовжується відключення для черги 1/1.", "08:00-14:00 16:00-20:00"),
        ("До 00:00 продовжується, відключення для, черг 1/1 та 1/2.", "08:00-12:00 16:00-24:00"),
        ("До 03:00 продовжується відключення для черги 1/1", "00:00-03:00 08:00-12:00 16:00-20:00"),
        ("До 12:00 продовжується відключення для черги 1/1", "08:00-12:00 16:00-20:00"),
        # What does not fit the table, or is not understood, is not guessed.
        ("З 10:00 починається відключення для черги 1/1", None),
        ("З 02:00 починається відключення для черги 1/1", None),
        ("До 18:00 продовжується відключення для черги 1/1", None),
        ("До 07:30 продовжується відключення для черги 1/1", None),
        ("З 10:00 до 12:00 скасовано відключення для черги 1/1", None),
        ("З 10:00 починається включення для черги 1/1", None),
        ("З 10:00 до 12:00 додатково не відключається черга 1/1", None),
        ("З 25:00 до 26:00 додатково відключається черга 1/1", None),
        ("З 10:75 до 12:00 додатково відключається черга 1/1", None),
        ("З 10:00 до 10:00 додатково відключається черга 1/1", None),
    ],
)
def test_change_lines(line, expected):
    today, tomorrow = changed(("16 грудня", f"🕗 {line}"))
    assert brief(today, "1.1") == expected
    if expected is None:
        assert today.unknown == {"1.1": f"{chernihiv.ON_PICTURE}; зміни: {line}"}
    assert brief(today, "5.1") == "08:00-12:00 16:00-20:00"  # not named
    assert brief(tomorrow, "1.1") == "08:00-12:00 16:00-20:00"


def test_changes_add_up_and_a_new_table_replaces_them():
    first = ("16 грудня", "🕗 До 13:00 продовжується відключення для черги 1/1.")
    second = ("16 грудня", "🕗 До 14:30 продовжується відключення для черги 1/1.<br/>🕗 З 15:30 починається відключення для черги 1/1.")
    assert brief(changed(first, second)[0], "1.1") == "08:00-14:30 15:30-20:00"
    # Once a queue is unknown, later changes do not make it known.
    lost = ("16 грудня", "🕗 З 09:00 починається відключення для черги 1/1.")
    today, _ = changed(lost, first)
    assert today.unknown["1.1"].count("черги 1/1") == 2
    # «Перевірте свій графік!» without a picture we see: the hours known are out of date.
    today, tomorrow = changed(first, ("16 грудня", "🕗 Перевірте свій графік!"))
    assert set(today.unknown.values()) == {chernihiv.ON_PICTURE} and len(today.unknown) == 12
    assert today.image_url.endswith("/5") and not tomorrow.unknown


def test_changes_across_midnight():
    today, tomorrow = changed(("16 грудня", "🕗 З 23:30 до 02:30 додатково відключаються черги 2/1 та 2/2."))
    assert brief(today, "2.1") == "08:00-12:00 16:00-20:00 23:30-24:00"
    assert brief(tomorrow, "2.2") == "00:00-02:30 08:00-12:00 16:00-20:00"
    today, tomorrow = changed((
        "16 і 17 грудня",
        "🕗 До 23:00 продовжується відключення для черги 4/2.<br/>🕗 З 23:30 починається відключення для черги 6/1.<br/>"
        "🕗 До 01:30 продовжується відключення для черг 1/1 та 1/2.",
    ))  # fmt: skip
    assert brief(today, "4.2") == "08:00-12:00 16:00-23:00" and brief(tomorrow, "4.2") == "08:00-12:00 16:00-20:00"
    assert brief(today, "6.1").endswith("23:30-24:00") and brief(tomorrow, "6.1") == "08:00-12:00 16:00-20:00"
    assert brief(today, "1.1") == "08:00-12:00 16:00-20:00" and brief(tomorrow, "1.1").startswith("00:00-01:30 ")


def test_changes_for_some_districts():
    districts = "16 грудня для Ніжинського, Прилуцького і частково Новгород-Сіверського районів"
    today, tomorrow = changed(
        (districts, "🕗 До 14:00 продовжується відключення для черги 1/1.<br/>🕗 З 09:00 починається відключення для черги 2/1."),
        ("16 грудня", "🕗 З 13:00 починається відключення для черги 1/1."),
    )
    # Possible for a queue, as only a part of it is there; a change for all does not depend on it.
    assert brief(today, "1.1") == "08:00-12:00 12:00-13:00? 13:00-20:00"
    # One that does not fit does not make the queue unknown for the rest of the oblast.
    assert brief(today, "2.1") == "08:00-12:00 16:00-20:00" and not today.unknown
    assert today.notes[0] == (
        "Зміни лише для Ніжинського, Прилуцького і частково Новгород-Сіверського районів: "
        "До 14:00 продовжується відключення для черги 1/1"
    )
    assert len(today.notes) == 2 and not tomorrow.notes


def test_a_tall_picture_is_a_new_table():
    def post(style: str, height: str, words="сьогодні маємо значні зміни у Графіку погодинних відключень (ГПВ) ☝️ , перевірте свій!"):
        return chernihiv.parse_channel(
            '<section class="tgme_channel_history"><div class="tgme_widget_message" data-post="chernigivoblenergo/7">'
            f'<a class="tgme_widget_message_photo_wrap" style="{style}"><div class="tgme_widget_message_photo" style="padding-top:{height}">'
            f'</div></a><div class="tgme_widget_message_text">{words}</div><time datetime="2026-12-16T10:00:00+00:00"></time></div></section>'
        ).posts

    url = "https://cdn4.telesco.pe/file/Abc-_1.jpg"
    (today,) = post(f"width:471px;background-image:url('{url}')", "133.33333%")
    assert today.days == (date(2026, 12, 16),) and today.table and today.picture == url
    change = "маємо зміни у Графіку погодинних відключень на 16 грудня<br/>🕗 З 10:00 до 12:00 додатково відключається черга 1/1"
    (banner,) = post(f"background-image:url('{url}')", "52.5%", change)
    assert not banner.table and banner.picture is None and len(banner.lines) == 1
    # Only Telegram's own picture hosts are followed.
    for address in ("https://evil.example/file/a.jpg", "http://cdn4.telesco.pe/file/a.jpg", "https://cdn4.telesco.pe.evil.example/file/a.jpg",
                    "https://cdn4.telesco.pe@evil.example/file/a.jpg", "https://cdn4.telesco.pe/file/../a.jpg", "file:///etc/passwd"):  # fmt: skip
        (hostile,) = post(f"background-image:url('{address}')", "133%", change)
        assert hostile.table and hostile.picture is None
