from dataclasses import dataclass
from uuid import UUID

from twobrain_rec_server.domain.statuses import UploadStrategy


@dataclass(frozen=True, slots=True)
class UploadAuthorization:
    upload_strategy: UploadStrategy
    workspace_id: UUID
    device_id: UUID
    server_mediated: bool = True

