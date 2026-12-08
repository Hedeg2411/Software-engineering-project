"""TC-01: attachment size limit (FR-08, UC-02 E02.1). 1 MB = 1,048,576 bytes; 25 MB itself is allowed."""

from __future__ import annotations

import pytest

from malemail import config
from malemail.controllers.mail_controller import MailController, validate_attachment
from malemail.models.entities import Account, OutgoingEmail
from malemail.models.errors import AttachmentTooLargeError
from malemail.models.outbound_mime_service import OutboundMimeService

MB = 1024 * 1024
LIMIT = 25 * MB


def test_limit_constant():
    assert config.ATTACHMENT_LIMIT_BYTES == LIMIT


@pytest.mark.parametrize(
    "sizes, ok",
    [
        ([], True),  # no attachment
        ([0], True),  # empty file
        ([1], True),
        ([LIMIT - 1], True),  # just below
        ([LIMIT], True),  # exactly 25 MB is allowed
        ([LIMIT + 1], False),  # one byte above
        ([30 * MB], False),
        ([10 * MB, 10 * MB, 5 * MB], True),  # several files, total exactly 25 MB
        ([10 * MB, 10 * MB, 5 * MB + 1], False),  # several files, total above
    ],
)
def test_validate_attachment_boundaries(sizes, ok):
    result = validate_attachment(sizes)
    assert result.ok is ok
    assert result.total_bytes == sum(sizes)
    if not ok:
        assert "25 MB" in result.message


def test_design_name_alias():
    assert MailController.validateAttachment([LIMIT + 1]).ok is False


def test_composer_blocks_send_above_limit(qtbot, tmp_path):
    from malemail.views.composer_view import ComposerView
    from malemail.views.theme import DARK

    composer = ComposerView()
    qtbot.addWidget(composer)
    composer.apply_theme(DARK)
    composer.set_validator(validate_attachment)
    big = tmp_path / "big.bin"
    with open(big, "wb") as fh:
        fh.truncate(LIMIT + 1)
    composer._attachment_paths = [str(big)]
    composer._refresh_attachments()
    assert not composer._send.isEnabled()
    assert "25 MB" in composer._warning.text()

    composer._remove_attachment(str(big), None)  # removing the file enables Send again
    assert composer._send.isEnabled()


def test_outbound_rejects_oversized_even_if_ui_is_bypassed(storage, tmp_path):
    big = tmp_path / "big.bin"
    with open(big, "wb") as fh:
        fh.truncate(LIMIT + 1)

    def smtp_factory(*_a, **_k):  # must never be reached
        raise AssertionError("SMTP must not be contacted")

    service = OutboundMimeService(storage, auth=None, smtp_factory=smtp_factory)
    account = Account(id=1, email="me@example.com", provider="google")
    with pytest.raises(AttachmentTooLargeError):
        service.send(account, OutgoingEmail(to=["a@example.com"], subject="x", attachment_paths=[str(big)]))
