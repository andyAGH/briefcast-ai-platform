"""Render only the exact reviewed SSML packaged by the operator."""

import base64
import hashlib
import json
from pathlib import Path

import boto3
from botocore.config import Config


def handler(event, context):
    ssml = json.loads((Path(__file__).resolve().parents[1] / "approved.json").read_text())[
        event["key"]
    ]
    if hashlib.sha256(ssml.encode()).hexdigest() != event["key"]:
        raise ValueError("Unapproved text")
    client = boto3.client("polly", config=Config(retries={"total_max_attempts": 1}))
    r = client.synthesize_speech(
        Engine="neural",
        LanguageCode="en-SG",
        VoiceId="Jasmine",
        TextType="ssml",
        Text=ssml,
        OutputFormat="mp3",
        SampleRate="24000",
    )
    with r["AudioStream"] as stream:
        return dict(
            audio=base64.b64encode(stream.read()).decode(), characters=r["RequestCharacters"]
        )
