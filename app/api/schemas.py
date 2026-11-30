"""Pydantic v2 request validation schemas for the AkelaSaathi REST API."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class UtteranceRequest(BaseModel):
    parentId: str = "parent_maa_01"
    utterance: str = Field(min_length=1, max_length=1000)
    slot: Literal["morning", "afternoon", "evening", "late_evening"] = "evening"
    durationSeconds: int = Field(default=95, ge=0, le=7200)
    audioBase64: str | None = None


class SimulateCallRequest(BaseModel):
    parentId: str = "parent_maa_01"
    slot: Literal["morning", "afternoon", "evening", "late_evening"] = "evening"
    durationSeconds: int = Field(default=95, ge=0, le=7200)
    voicedSeconds: int = Field(default=60, ge=0, le=7200)
    snrDb: float = Field(default=21.0, ge=-20.0, le=80.0)
    clippingRatio: float = Field(default=0.0, ge=0.0, le=1.0)
    transcript: str = ""
    affectMode: Literal["calm", "quiet"] = "calm"


class StripOcrRequest(BaseModel):
    imageBase64: str = Field(min_length=20)


class StripVerifyRequest(BaseModel):
    parentId: str = "parent_maa_01"
    ocrText: str = ""
    blurScore: float = Field(default=160.0, ge=0.0, le=5000.0)
    glareFraction: float = Field(default=0.02, ge=0.0, le=1.0)
    retakes: int = Field(default=0, ge=0, le=10)
    imageBase64: str | None = None


class BestTimeUpdateRequest(BaseModel):
    overrideSlot: Literal["morning", "afternoon", "evening", "late_evening"] | None = None
    blockSlot: Literal["morning", "afternoon", "evening", "late_evening"] | None = None
    unblockSlot: Literal["morning", "afternoon", "evening", "late_evening"] | None = None
    reason: str = "family"
    logRewardSlot: Literal["morning", "afternoon", "evening", "late_evening"] | None = None
    reward: float | None = Field(default=None, ge=0.0, le=1.0)


class ReplaySimulationRequest(BaseModel):
    numParents: int = Field(default=50, ge=5, le=500)
    days: int = Field(default=30, ge=5, le=180)


class ScheduleCreateRequest(BaseModel):
    drugName: str = Field(min_length=1, max_length=120)
    strengthValue: float = Field(gt=0.0, le=10000.0)
    strengthUnit: str = Field(min_length=1, max_length=20)
    timeOfDay: str = Field(min_length=1, max_length=60)


class DigestGenerateRequest(BaseModel):
    parentId: str = "parent_maa_01"


class WhatsAppReplyRequest(BaseModel):
    parentId: str = "parent_maa_01"
    reply: str = Field(default="", max_length=500)


class EscalationTriggerRequest(BaseModel):
    parentId: str = "parent_maa_01"
    phrase: str = Field(default="bachao", min_length=1, max_length=200)


class EscalationAdvanceRequest(BaseModel):
    escId: str = Field(min_length=1)
    signal: str = Field(min_length=1, max_length=100)


class ConsentUpdateRequest(BaseModel):
    parentId: str = "parent_maa_01"
    scope: Literal["call_features", "digest", "keyword_listening"]
    granted: bool


class ParentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    city: str = Field(default="Lucknow", max_length=80)
    phone: str = Field(min_length=5, max_length=30)
    language: str = "hinglish"
    gender: Literal["female", "male"] = "female"
    salutation: str | None = Field(default=None, max_length=40)


class ParentUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    city: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, min_length=5, max_length=30)
    gender: Literal["female", "male"] | None = None
    salutation: str | None = Field(default=None, max_length=40)


class WebAuthnRegisterOptionsRequest(BaseModel):
    userId: str = "rohan_caregiver"
    displayName: str = "Rohan (Caregiver)"
    rpId: str = "localhost"


class WebAuthnRegisterVerifyRequest(BaseModel):
    id: str = ""
    credentialId: str = ""
    clientDataJSON: str = Field(min_length=1)
    attestationObject: str = ""
    transports: list[str] | None = None
    displayName: str = "Rohan (Caregiver)"


class WebAuthnLoginOptionsRequest(BaseModel):
    rpId: str = "localhost"


class WebAuthnLoginVerifyRequest(BaseModel):
    id: str = ""
    credentialId: str = ""
    clientDataJSON: str = Field(min_length=1)


class FaceAuthRequest(BaseModel):
    imageBase64: str = Field(min_length=20)
    userId: str = "rohan_caregiver"
    displayName: str = "Rohan (Caregiver)"


class DemoLoginRequest(BaseModel):
    userId: str = "rohan_caregiver"
    displayName: str = "Rohan (Caregiver)"


class ServiceKeysUpdateRequest(BaseModel):
    SARVAM_API_KEY: str | None = None
    GROQ_API_KEY: str | None = None
    GEMINI_API_KEY: str | None = None
    TWILIO_ACCOUNT_SID: str | None = None
    TWILIO_AUTH_TOKEN: str | None = None
    TWILIO_PHONE_NUMBER: str | None = None
    WHATSAPP_TOKEN: str | None = None
    WHATSAPP_PHONE_ID: str | None = None
    WHATSAPP_VERIFY_TOKEN: str | None = None


class CreateApiKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: str = "read,write"


class TtsSynthesizeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    gender: Literal["female", "male"] = "female"
    speaker: str | None = None
    pace: float = Field(default=0.96, ge=0.5, le=1.5)
