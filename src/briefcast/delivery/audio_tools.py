import html
import re


def frames(data):
    pos = 0
    if data.startswith(b"ID3"):
        pos = 10 + sum(v << s for v, s in zip(data[6:10], [21, 14, 7, 0]))
    start = pos
    ms = 0
    while pos < len(data):
        h = data[pos : pos + 4]
        if len(h) != 4 or h[:2] != bytes.fromhex("fff3") or h[2] & 12 != 4:
            raise ValueError("Expected 24 kHz MPEG2 layer 3")
        rate = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160][h[2] >> 4]
        if not rate:
            raise ValueError("Invalid bitrate")
        pos += rate * 3 + ((h[2] >> 1) & 1)
        ms += 24
    if pos != len(data) or not ms:
        raise ValueError("Truncated audio")
    return data[start:], ms


def chunks(text):
    parts = re.split(r"\n\s*\n", text.strip())
    speech = []
    block = ""
    for para in parts:
        para = (
            para.replace("HBM4E", "H B M four E")
            .replace("HBM", "H B M")
            .replace("DRAM", "D ram")
            .replace("SK hynix", "S K high nix")
            .replace("PDF Solutions", "P D F Solutions")
            .replace("ChipAgents", "Chip Agents")
            .replace("eMemory", "E Memory")
            .replace("AWS", "A W S")
            .replace("OpenAI", "Open A I")
        )
        if not para.endswith((".", "?", "!")):
            para += "."
        if len(html.unescape(re.sub(r"<[^>]+>", "", block))) + len(para) > 2960 and block:
            speech.append("<speak>" + block + "</speak>")
            block = ""
        block += html.escape(para, quote=False) + '<break time="550ms"/>'
    speech.append("<speak>" + block + "</speak>")
    if any(len(s) > 5700 for s in speech):
        raise ValueError("Long paragraph")
    return speech
