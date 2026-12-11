import base64
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import pytest
from PIL import Image
from fake import fake_group_message_event_v11
from nonebug import App


@pytest.mark.asyncio
async def test_pip(app: App):
    import nonebot
    from nonebot.adapters.onebot.v11 import Bot, Message
    from nonebot.adapters.onebot.v11 import Adapter as OnebotV11Adapter

    event = fake_group_message_event_v11(message="pip install nonebot2")
    try:
        from nonebot_plugin_template import pip  # type:ignore
    except ImportError:
        pytest.skip("nonebot_plugin_template.pip not found")

    async with app.test_matcher(pip) as ctx:
        adapter = nonebot.get_adapter(OnebotV11Adapter)
        bot = ctx.create_bot(base=Bot, adapter=adapter)
        ctx.receive_event(bot, event)
        ctx.should_call_send(event, Message("nonebot2"), result=None, bot=bot)
        ctx.should_finished()


def test_censor_text():
    from nonebot_plugin_onebot2tg import forwarder

    forwarder.config.onebot2tg_blocked_words = ["badword", "敏感词"]
    try:
        assert forwarder._censor_text("hello world") == "hello world"
        assert forwarder._censor_text("") == ""
        assert forwarder._censor_text("this is badword!") == "this is ****!"
        assert forwarder._censor_text("BADWORD") == "****"
        assert forwarder._censor_text("有敏感词哦") == "有****哦"
        assert forwarder._censor_text("badword和敏感词") == "****和****"
    finally:
        forwarder.config.onebot2tg_blocked_words = []


def test_censor_text_empty_config():
    from nonebot_plugin_onebot2tg import forwarder

    forwarder.config.onebot2tg_blocked_words = []
    assert forwarder._censor_text("任何内容") == "任何内容"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("url", "file_name", "expected_type"),
    [
        ("https://example.com/image.jpg", "image.jpg", "photo"),
        ("https://example.com/download?id=1", "animated.gif", "animation"),
        ("https://example.com/animated.gif?size=512", "", "animation"),
    ],
)
async def test_qq_image_type_is_preserved(url, file_name, expected_type):
    from nonebot.adapters.onebot.v11 import Message, MessageSegment

    from nonebot_plugin_onebot2tg import forwarder

    bot = SimpleNamespace(
        get_image=AsyncMock(return_value={"url": url, "file_name": file_name})
    )
    event = fake_group_message_event_v11(
        message=Message([MessageSegment.image("image-file")])
    )

    caption, files = await forwarder._ob11_message_to_tg(bot, event)

    assert caption == ""
    assert len(files) == 1
    assert files[0].type == expected_type
    assert files[0].data["file"] == url


@pytest.mark.asyncio
async def test_tg_links_are_forwarded_as_text():
    from nonebot.adapters.telegram.message import Entity, Message

    from nonebot_plugin_onebot2tg import forwarder

    event = SimpleNamespace(
        get_message=lambda: Message(
            [
                Entity.url("https://example.com"),
                Entity.text(" "),
                Entity.text_link("项目文档", "https://example.com/docs"),
            ]
        )
    )

    result = await forwarder._tg_message_to_ob11(SimpleNamespace(), event)

    assert result.extract_plain_text() == (
        "https://example.com 项目文档 (https://example.com/docs)"
    )


@pytest.mark.asyncio
async def test_tg_webp_sticker_is_converted_to_png(monkeypatch):
    from nonebot.adapters.telegram.message import Message, MessageSegment

    from nonebot_plugin_onebot2tg import forwarder

    webp = BytesIO()
    Image.new("RGBA", (8, 8), (255, 0, 0, 128)).save(webp, format="WEBP")
    monkeypatch.setattr(
        forwarder,
        "_download_tg_file",
        AsyncMock(return_value=webp.getvalue()),
    )
    event = SimpleNamespace(
        get_message=lambda: Message(
            [MessageSegment("sticker", {"file": "sticker-file-id"})]
        )
    )

    result = await forwarder._tg_message_to_ob11(SimpleNamespace(), event)

    assert result[0].type == "image"
    encoded = result[0].data["file"].removeprefix("base64://")
    with Image.open(BytesIO(base64.b64decode(encoded))) as image:
        assert image.format == "PNG"
        assert image.mode == "RGBA"


@pytest.mark.asyncio
async def test_tg_animated_sticker_uses_thumbnail(monkeypatch):
    from nonebot.adapters.telegram.message import Message, MessageSegment

    from nonebot_plugin_onebot2tg import forwarder

    thumbnail = BytesIO()
    Image.new("RGB", (8, 8), "blue").save(thumbnail, format="WEBP")
    download = AsyncMock(side_effect=[b"unsupported-tgs-data", thumbnail.getvalue()])
    monkeypatch.setattr(forwarder, "_download_tg_file", download)
    event = SimpleNamespace(
        get_message=lambda: Message(
            [MessageSegment("sticker", {"file": "animated-sticker-id"})]
        ),
        telegram_model=SimpleNamespace(
            message=SimpleNamespace(
                sticker=SimpleNamespace(
                    thumbnail=SimpleNamespace(file_id="sticker-thumbnail-id")
                )
            )
        ),
    )

    result = await forwarder._tg_message_to_ob11(SimpleNamespace(), event)

    assert result[0].type == "image"
    assert download.await_count == 2
    tg_bot = download.await_args_list[0].args[0]
    assert download.await_args_list == [
        call(tg_bot, "animated-sticker-id"),
        call(tg_bot, "sticker-thumbnail-id"),
    ]


@pytest.mark.asyncio
async def test_send_to_tg_returns_every_message_id():
    from nonebot.adapters.telegram.message import File

    from nonebot_plugin_onebot2tg import forwarder

    tg_bot = SimpleNamespace(
        send_to=AsyncMock(
            side_effect=[
                SimpleNamespace(message_id=101),
                SimpleNamespace(message_id=102),
            ]
        )
    )

    result = await forwarder._send_to_tg(
        tg_bot,
        -100123,
        "QQ 用户",
        "两张图",
        [
            File.photo("https://example.com/1.jpg"),
            File.photo("https://example.com/2.jpg"),
        ],
        "测试",
    )

    assert result == [101, 102]


@pytest.mark.asyncio
async def test_message_store_persists_across_reopen(tmp_path):
    from nonebot_plugin_onebot2tg.storage import MessageStore

    db_path = tmp_path / "persistent-recall.sqlite3"
    store = MessageStore(db_path)
    await store.save(87654321, 321, -100123, [201, 202])

    reopened_store = MessageStore(db_path)

    assert await reopened_store.get(87654321, 321) == [
        (-100123, 201),
        (-100123, 202),
    ]
    await reopened_store.delete(87654321, 321)
    assert await reopened_store.get(87654321, 321) == []


@pytest.mark.asyncio
async def test_group_recall_deletes_all_forwarded_messages(monkeypatch, tmp_path):
    from nonebot.adapters.onebot.v11 import GroupRecallNoticeEvent

    from nonebot_plugin_onebot2tg import forwarder
    from nonebot_plugin_onebot2tg.storage import MessageStore

    store = MessageStore(tmp_path / "recall-test.sqlite3")
    monkeypatch.setattr(forwarder, "message_store", store)
    tg_bot = SimpleNamespace(delete_message=AsyncMock())
    ob11_bot = SimpleNamespace()
    monkeypatch.setattr(forwarder, "get_tg_bot", AsyncMock(return_value=tg_bot))
    monkeypatch.setattr(forwarder, "get_ob11_bot", AsyncMock(return_value=ob11_bot))
    monkeypatch.setattr(
        forwarder,
        "_ob11_message_to_tg",
        AsyncMock(return_value=("hello", [])),
    )
    monkeypatch.setattr(forwarder, "_send_to_tg", AsyncMock(return_value=[201, 202]))
    monkeypatch.setattr(forwarder, "_bridge_qq_to_tg_paused", False)
    monkeypatch.setattr(forwarder.config, "onebot2tg_enable_bridge", True)
    monkeypatch.setattr(forwarder.config, "onebot2tg_enable_forward", False)
    monkeypatch.setattr(forwarder.config, "onebot2tg_bridge_group_id", 87654321)
    monkeypatch.setattr(forwarder.config, "onebot2tg_bridge_tg_chat_id", -100123)

    event = fake_group_message_event_v11(message_id=321, message="hello")
    await forwarder.handle_ob11_message(event)
    assert await store.get(87654321, 321) == [(-100123, 201), (-100123, 202)]

    recall = GroupRecallNoticeEvent(
        time=1000001,
        self_id=1,
        post_type="notice",
        notice_type="group_recall",
        user_id=12345678,
        group_id=87654321,
        operator_id=12345678,
        message_id=321,
    )
    await forwarder.handle_ob11_group_recall(recall)

    assert tg_bot.delete_message.await_args_list == [
        call(chat_id=-100123, message_id=201),
        call(chat_id=-100123, message_id=202),
    ]
    assert await store.get(87654321, 321) == []
