"""Report API schemas (PRD section 8.8)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ReportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    query_run_id: uuid.UUID
    title: str
    markdown_content: str
    created_at: datetime
