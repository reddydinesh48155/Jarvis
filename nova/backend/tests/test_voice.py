from unittest.mock import MagicMock, patch

import pytest

from app.core.config import settings


def register_and_get_access_token(client, email="voice@example.com"):
    response = client.post(
        "/auth/register",
        json={"email": email, "password": "correct-horse-battery"},
    )
    assert response.status_code == 201
    return response.json()["access_token"]


def test_voice_token_requires_authentication(client):
    response = client.post("/voice/token")

    assert response.status_code == 401


def test_voice_token_returns_livekit_connection_details(client):
    access_token = register_and_get_access_token(client)
    token_builder = MagicMock()
    token_builder.with_identity.return_value = token_builder
    token_builder.with_name.return_value = token_builder
    token_builder.with_ttl.return_value = token_builder
    token_builder.with_grants.return_value = token_builder
    token_builder.with_room_config.return_value = token_builder
    token_builder.to_jwt.return_value = "header.payload.signature"

    with patch("app.services.voice.api.AccessToken", return_value=token_builder) as access_token_factory:
        response = client.post(
            "/voice/token",
            headers={"Authorization": f"Bearer {access_token}"},
        )

    assert response.status_code == 200
    body = response.json()
    # Use the actual settings value — the real .env may override the test default
    assert body["server_url"] == settings.livekit_url
    assert body["room_name"].startswith("nova-user-")
    assert body["participant_identity"] == body["room_name"]
    assert body["participant_token"] == "header.payload.signature"
    assert body["expires_in"] == 3600

    access_token_factory.assert_called_once_with(settings.livekit_api_key, settings.livekit_api_secret)
    grants = token_builder.with_grants.call_args.args[0]
    assert grants.room_join is True
    assert grants.can_publish is True
    assert grants.can_subscribe is True
    assert grants.can_publish_data is True
    assert token_builder.with_room_config.call_args.args[0].agents[0].agent_name == settings.livekit_agent_name


def test_silence_detector_adaptive_noise_and_echo_gate():
    import struct
    rtc = pytest.importorskip("livekit.rtc", reason="livekit-rtc native bindings not available")
    from app.voice.worker import SilenceDetector

    def make_frame(amplitude: int, samples: int = 960) -> rtc.AudioFrame:
        return rtc.AudioFrame(
            data=struct.pack(f"<{samples}h", *([amplitude] * samples)),
            sample_rate=48000,
            num_channels=1,
            samples_per_channel=samples,
        )

    detector = SilenceDetector()
    # Ambient 400-RMS hum raises adaptive threshold above 550-RMS bursts
    for _ in range(20):
        speaking, completed = detector.observe(make_frame(400))
        assert speaking is False
        assert completed is None
    assert detector.current_threshold() > 700.0

    # Normal speaker echo (900 RMS) is gated while agent is speaking or in cooldown
    speaking_echo, _ = detector.observe(make_frame(900), is_agent_speaking=True)
    assert speaking_echo is False
    speaking_cool, _ = detector.observe(make_frame(900), in_echo_cooldown=True)
    assert speaking_cool is False

    # High-energy user barge-in (4000 RMS) penetrates echo gate cleanly
    speaking_barge, _ = detector.observe(make_frame(4000), is_agent_speaking=True)
    assert speaking_barge is True

    # Brief transient click (20ms) followed by 0.60s silence resets cleanly without emitting audio
    click_detector = SilenceDetector()
    click_detector.observe(make_frame(1200, samples=960))
    for _ in range(30):
        spk, completed = click_detector.observe(make_frame(50, samples=960))
        assert completed is None
    assert click_detector.is_speaking is False

    # Sustained speech (>= 0.15s) followed by 0.60s silence emits completed utterance frames
    speech_detector = SilenceDetector()
    for _ in range(10):  # 200ms at 48kHz (960 samples = 20ms/frame)
        spk, completed = speech_detector.observe(make_frame(1500, samples=960))
        assert spk is True
        assert completed is None
    emitted = None
    for _ in range(30):
        _, completed = speech_detector.observe(make_frame(50, samples=960))
        if completed is not None:
            emitted = completed
            break
    assert emitted is not None and len(emitted) >= 10
