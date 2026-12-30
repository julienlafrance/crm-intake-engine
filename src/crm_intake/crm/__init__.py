"""The CRM behind one small interface, with two implementations: Salesforce and memory."""

from .base import Crm, CrmError, DuplicateError
from .memory import MemoryCrm

__all__ = ["Crm", "CrmError", "DuplicateError", "MemoryCrm"]
