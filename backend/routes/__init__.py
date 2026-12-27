"""The API addresses, one file per screen: patient, doctor and reception."""
from pydantic import BaseModel


class MessageRequest(BaseModel):
    text: str
