"""Preserve duplicate JSON fields for the strict command decoder."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request


async def raw_json(request: Request) -> str:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(422, "请提交 JSON 对象")
    body = await request.body()
    try:
        return body.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "请求需要 UTF-8 编码") from None


RawJson = Annotated[str, Depends(raw_json)]
