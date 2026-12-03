"""凭证加密：用应用主密钥 KEK 派生数据密钥，AES-GCM 加密明文口令。

主密钥来自环境变量，不入库、不进代码仓库（对应文档 3.2 加密存储）。
"""
from __future__ import annotations

import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def _derive_key(master_key: str) -> bytes:
    """从主密钥派生 32 字节 AES 密钥（SHA256 单向派生）。"""
    return hashlib.sha256(master_key.encode("utf-8")).digest()


def encrypt(plaintext: str, master_key: str) -> str:
    """AES-GCM 加密，返回 base64(nonce + ciphertext)。"""
    if not plaintext:
        return ""
    aes = AESGCM(_derive_key(master_key))
    nonce = os.urandom(12)
    ct = aes.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.b64encode(nonce + ct).decode("ascii")


def decrypt(ciphertext: str, master_key: str) -> str:
    """解密，兼容空串。"""
    if not ciphertext:
        return ""
    aes = AESGCM(_derive_key(master_key))
    raw = base64.b64decode(ciphertext)
    nonce, ct = raw[:12], raw[12:]
    return aes.decrypt(nonce, ct, None).decode("utf-8")


def mask(plaintext: str) -> str:
    """脱敏展示：只保留首尾各 2 位。"""
    if not plaintext:
        return ""
    if len(plaintext) <= 4:
        return "*" * len(plaintext)
    return plaintext[:2] + "*" * (len(plaintext) - 4) + plaintext[-2:]
