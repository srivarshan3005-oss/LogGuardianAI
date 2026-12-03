"""Milestone 2: safe file intake, text extraction, project (ZIP) inspection and
retrieval over extracted text.

Trust model: every uploaded file and all text extracted from it is UNTRUSTED.
Parsing runs in a separate, resource-limited process (see worker.py); the main
server never parses an upload in-process.
"""
