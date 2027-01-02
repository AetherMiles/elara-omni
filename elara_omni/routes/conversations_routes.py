"""Dedicated Conversations, SSE Stream, Attachments, Approvals, Pet Chat & Voice HTTP routes."""

from __future__ import annotations

import json
import queue
from http import HTTPStatus
from typing import Any

from elara_omni.media_ingest import ingest_chat_attachment
from elara_omni.router import OmniRouter, RequestContext
from elara_omni.skydive import synthesize_tts_mp3
from elara_omni.stt_audio import _transcribe_audio_offline


def register_conversations_routes(router: OmniRouter, engine: Any) -> None:
    """Register conversations, SSE stream, attachments, approvals, pet chat, STT, and TTS."""

    @router.get("/api/conversations", owner="conversations")
    def _list_convs(ctx: RequestContext) -> None:
        ctx.send_json(
            {
                "conversations": engine.store.list_conversations(
                    status=ctx.query_one("status", "all"),
                    agent_id=ctx.query_one("agent_id"),
                    query=ctx.query_one("q"),
                )
            }
        )

    @router.post("/api/conversations", owner="conversations")
    def _create_conv(ctx: RequestContext) -> None:
        body = ctx.read_json()
        conv = engine.store.create_conversation(
            title=str(body.get("title") or "新对话"),
            agent_id=str(body.get("agent_id") or engine.settings.get().default_agent),
            workspace=str(body.get("workspace") or engine.settings.get().default_workspace),
        )
        ctx.send_json({"conversation": conv})

    @router.get("/api/conversations/{cid}/messages", owner="conversations")
    def _conv_messages(ctx: RequestContext) -> None:
        cid = ctx.params["cid"]
        engine.store.update_conversation(cid, unread=0)
        ctx.send_json(
            {
                "conversation": engine.store.get_conversation(cid),
                "messages": engine.store.list_messages(cid),
                "artifacts": engine.store.list_artifacts(cid),
                "pending_approvals": engine.list_pending_approvals(cid),
                "telemetry": engine.get_telemetry(cid),
            }
        )

    @router.get("/api/conversations/{cid}/export.zip", owner="conversations")
    def _conv_export(ctx: RequestContext) -> None:
        cid = ctx.params["cid"]
        blob = engine.store.export_conversation_zip(cid)
        ctx.send_bytes(
            blob,
            "application/zip",
            extra_headers={"Content-Disposition": f'attachment; filename="elara-{cid}.zip"'},
        )

    @router.post("/api/conversations/{cid}/rename", owner="conversations")
    def _conv_rename(ctx: RequestContext) -> None:
        cid = ctx.params["cid"]
        body = ctx.read_json()
        title = str(body.get("title") or "").strip()
        if title:
            engine.store.update_conversation(cid, title=title[:48])
        ctx.send_json({"conversation": engine.store.get_conversation(cid)})

    @router.post("/api/conversations/{cid}/send", owner="conversations")
    def _conv_send(ctx: RequestContext) -> None:
        cid = ctx.params["cid"]
        body = ctx.read_json()
        txt = str(body.get("content") or "").strip()
        raw_imgs = body.get("images")
        img_list = raw_imgs if isinstance(raw_imgs, list) else []
        raw_atts = body.get("attachments")
        att_list = raw_atts if isinstance(raw_atts, list) else []
        if not txt and not img_list and not att_list:
            ctx.send_json({"error": "消息、图片或附件不能同时为空"}, status=400)
            return
        try:
            msg = engine.send_message_async(
                cid,
                txt,
                agent_id=str(body.get("agent_id") or "") or None,
                channel_id=str(body.get("channel_id") or "") or None,
                attach_screen=bool(body.get("attach_screen", False)),
                images=[str(x) for x in img_list[:4]],
                attachments=att_list,
                is_call=bool(body.get("is_call", False)),
            )
        except ValueError as exc:
            ctx.send_json({"error": str(exc)}, status=409)
            return
        ctx.send_json({"message": msg})

    @router.post("/api/conversations/{cid}/stop", owner="conversations")
    def _conv_stop(ctx: RequestContext) -> None:
        engine.stop_conversation(ctx.params["cid"])
        ctx.send_json({"ok": True})

    @router.delete("/api/conversations/{cid}", owner="conversations")
    def _conv_delete(ctx: RequestContext) -> None:
        engine.store.delete_conversation(ctx.params["cid"])
        ctx.send_json({"ok": True})

    @router.post("/api/attachments/ingest", owner="conversations")
    def _ingest_attachment(ctx: RequestContext) -> None:
        body_att = ctx.read_json(max_bytes=44_000_000)
        try:
            res_att = ingest_chat_attachment(
                filename=str(body_att.get("filename") or "attachment.bin"),
                content_b64=str(body_att.get("content_b64") or ""),
                mime=str(body_att.get("mime") or ""),
                transcribe_audio_fn=_transcribe_audio_offline,
            )
            ctx.send_json(res_att)
        except (ValueError, OSError) as exc:
            ctx.send_json({"ok": False, "error": str(exc)}, status=400)

    @router.post("/api/approvals/resolve", owner="conversations")
    def _resolve_approval(ctx: RequestContext) -> None:
        body = ctx.read_json()
        ok = engine.resolve_approval(
            str(body.get("approval_id") or ""), str(body.get("decision") or "deny")
        )
        ctx.send_json({"ok": ok})

    @router.post("/api/stt", owner="conversations")
    def _stt(ctx: RequestContext) -> None:
        body = ctx.read_json()
        b64 = str(body.get("audio_b64") or "").strip()
        ext = "".join(c for c in str(body.get("ext") or "wav") if c.isalnum())[:8] or "wav"
        if not b64:
            ctx.send_json({"ok": False, "error": "未收到音频数据"}, status=400)
            return
        ok_stt, txt_stt = _transcribe_audio_offline(b64, ext)
        ctx.send_json(
            {
                "ok": ok_stt,
                "text": txt_stt if ok_stt else "",
                "error": "" if ok_stt else txt_stt,
            },
            status=200 if ok_stt else 503,
        )

    @router.post("/api/tts", owner="conversations")
    def _tts(ctx: RequestContext) -> None:
        body = ctx.read_json()
        audio = synthesize_tts_mp3(
            str(body.get("text") or ""),
            voice_key=str(body.get("voice") or "xiaoyi"),
        )
        if not audio:
            ctx.send_json({"error": "语音合成暂不可用"}, status=503)
            return
        ctx.send_bytes(audio, "audio/mpeg", extra_headers={"Cache-Control": "no-store"})

    @router.post("/api/pet/chat", owner="conversations")
    def _pet_chat(ctx: RequestContext) -> None:
        body = ctx.read_json()
        txt = str(body.get("content") or "").strip()
        if not txt:
            ctx.send_json({"error": "消息不能为空"}, status=400)
            return
        pet_title = "✨ 桌面 3D 艾拉拉"
        convs = engine.store.list_conversations(query=pet_title, limit=5)
        pet_conv = next((c for c in convs if c.get("title") == pet_title), None)
        if pet_conv is None:
            pet_conv = engine.store.create_conversation(
                title=pet_title,
                agent_id="elara",
                workspace=engine.settings.get().default_workspace,
            )
        cid = str(pet_conv["id"])
        sub = engine.bus.subscribe(cid)
        h = ctx.handler
        try:
            engine.send_message_async(
                cid,
                txt,
                agent_id="elara",
                attach_screen=bool(body.get("attach_screen", False)),
            )
            h.send_response(HTTPStatus.OK)
            h.send_header("Content-Type", "text/event-stream; charset=utf-8")
            h.send_header("Cache-Control", "no-cache")
            h.send_header("Access-Control-Allow-Origin", "*")
            h.end_headers()
            while True:
                try:
                    ev = sub.get(timeout=45.0)
                except queue.Empty:
                    break
                frame = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()
                h.wfile.write(frame)
                h.wfile.flush()
                if ev.get("type") in ("done", "error", "emergency_stop"):
                    break
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            engine.bus.unsubscribe(cid, sub)

    @router.get("/api/stream", owner="conversations")
    def _sse_stream(ctx: RequestContext) -> None:
        cid = ctx.query_one("conv_id", "__global__")
        h = ctx.handler
        h.send_response(HTTPStatus.OK)
        h.send_header("Content-Type", "text/event-stream; charset=utf-8")
        h.send_header("Cache-Control", "no-cache")
        h.send_header("Connection", "keep-alive")
        h.send_header("Access-Control-Allow-Origin", "*")
        h.end_headers()
        sub = engine.bus.subscribe(cid)
        try:
            h.wfile.write(b": connected\n\n")
            h.wfile.flush()
            while True:
                try:
                    ev = sub.get(timeout=15.0)
                    frame = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()
                    h.wfile.write(frame)
                    h.wfile.flush()
                except queue.Empty:
                    h.wfile.write(b": keepalive\n\n")
                    h.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            engine.bus.unsubscribe(cid, sub)
