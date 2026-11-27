"""Channel Scrubber Profile Manager & Automated Lexical Noise Profiler."""

from collections import Counter
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional
from .db import get_channel_raw_transcripts

PROFILES_DIR = Path(__file__).resolve().parent / "profiles"
PROFILES_DIR.mkdir(parents=True, exist_ok=True)


def slugify(text: str) -> str:
    """Convert channel title into a filesystem-safe slug."""
    slug = text.lower().strip()
    slug = re.sub(r'[^a-z0-9]+', '_', slug)
    return slug.strip('_') or "default"


def load_channel_profile(channel_name_or_slug: Optional[str]) -> Dict[str, Any]:
    """Load channel-specific scrubber profile, falling back to default.json."""
    default_path = PROFILES_DIR / "default.json"
    default_profile = {
        "channel_slug": "default",
        "channel_title": "Default Baseline",
        "domain_hint": "ibc",
        "brand_aliases": [],
        "host_names": [],
        "intro_patterns": [],
        "outro_patterns": [],
        "custom_disclaimers": [],
        "custom_llm_guidelines": "",
    }
    if default_path.exists():
        try:
            default_profile = json.loads(default_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    if not channel_name_or_slug:
        return default_profile

    slug = slugify(channel_name_or_slug)
    profile_path = PROFILES_DIR / f"{slug}.json"

    # Also search by partial match if exact slug doesn't exist
    if not profile_path.exists():
        for p in PROFILES_DIR.glob("*.json"):
            if p.stem != "default" and (slug in p.stem or p.stem in slug):
                profile_path = p
                break

    if profile_path.exists():
        try:
            custom = json.loads(profile_path.read_text(encoding="utf-8"))
            # Merge with default structure
            merged = {**default_profile, **custom}
            return merged
        except Exception as e:
            print(f"[profiles] Warning: could not parse {profile_path}: {e}")

    return default_profile


def save_channel_profile(profile: Dict[str, Any]) -> Path:
    """Save or update a channel profile JSON."""
    slug = profile.get("channel_slug") or slugify(profile.get("channel_title", "default"))
    profile["channel_slug"] = slug
    path = PROFILES_DIR / f"{slug}.json"
    path.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return path


def list_available_profiles() -> List[str]:
    """List names of all saved channel profiles."""
    return [p.stem for p in PROFILES_DIR.glob("*.json")]


def _extract_ngrams(words: List[str], n: int) -> List[str]:
    """Generate n-grams from a list of tokens."""
    return [" ".join(words[i:i + n]) for i in range(len(words) - n + 1)]


def profile_channel_noise(channel_title: str, sample_size: int = 30) -> Dict[str, Any]:
    """Inspect raw transcripts for a channel to identify recurring intro/outro noise.
    
    Extracts high-frequency phrases in the opening and closing transcript blocks.
    """
    records = get_channel_raw_transcripts(channel_title, limit=sample_size)
    if not records:
        print(f"[profiler] No raw transcripts found in database for channel: '{channel_title}'.")
        return {}

    print(f"\n[profiler] Profiling {len(records)} raw transcripts for channel '{channel_title}'...")

    intro_ngrams = Counter()
    outro_ngrams = Counter()

    for r in records:
        raw = r.get("raw_transcript") or ""
        tokens = [w.lower() for w in re.findall(r'[a-zA-Z0-9#]+', raw)]
        if len(tokens) < 40:
            continue

        # Opening 150 words
        intro_tokens = tokens[:150]
        # Closing 150 words
        outro_tokens = tokens[-150:]

        for n in (2, 3, 4):
            for ng in _extract_ngrams(intro_tokens, n):
                intro_ngrams[ng] += 1
            for ng in _extract_ngrams(outro_tokens, n):
                outro_ngrams[ng] += 1

    # Filter out extremely generic English ngrams
    stopwords = {"in", "the", "of", "and", "to", "a", "is", "that", "this", "it", "for", "as", "with", "we"}
    
    def is_informative(ng: str) -> bool:
        words = ng.split()
        return not all(w in stopwords for w in words) and len(ng) > 6

    top_intros = [
        (ng, count) for ng, count in intro_ngrams.most_common(50)
        if count >= 2 and is_informative(ng)
    ][:10]

    top_outros = [
        (ng, count) for ng, count in outro_ngrams.most_common(50)
        if count >= 2 and is_informative(ng)
    ][:10]

    slug = slugify(channel_title)
    existing_profile = load_channel_profile(slug)

    report = {
        "channel_title": channel_title,
        "channel_slug": slug,
        "sample_count": len(records),
        "recurring_intro_phrases": top_intros,
        "recurring_outro_phrases": top_outros,
        "existing_profile": existing_profile,
    }

    print(f"[profiler] Top recurring introductory phrases (detected across > {len(records)} videos):")
    for phrase, count in top_intros:
        print(f"  - '{phrase}' ({count} occurrences)")

    print(f"[profiler] Top recurring concluding phrases:")
    for phrase, count in top_outros:
        print(f"  - '{phrase}' ({count} occurrences)")

    return report
