"""AI Similar Incident Detection — compares an incident against the knowledge
base using a simple weighted signature/service/severity match. Cheap, fast,
and needs no AI call; upgrade to embeddings-based search later if desired."""
from app.models import KnowledgeBaseEntry, Incident


def find_similar(incident: Incident, kb_entries: list[KnowledgeBaseEntry], limit: int = 3) -> list[dict]:
    scored = []
    for kb in kb_entries:
        score = 0
        if kb.title == incident.title:
            score += 3
        if kb.service == incident.service:
            score += 2
        if kb.severity == incident.severity:
            score += 1
        if score > 0:
            scored.append((score, kb))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [{"score": s, "entry": kb} for s, kb in scored[:limit]]
