"""LLM-based noise removal, legal structuring, and Channel-Profile-Driven Anonymization Pipeline.

Guarantees:
1. Channel-profile specific scrubbing (brand aliases, partner names, custom intro/outro regexes).
2. Raw transcript audio/promotional noise pre-filtering.
3. Objective, third-person legal treatise synthesis.
4. Post-synthesis deterministic redaction of residual conversational/attribution artifacts.
5. Standardized citation cleaning: "(2021) ibclaw.in 83 DRAT" -> "(2021) DRAT".
"""

import json
import re
from typing import Any, Dict, List, Optional
from openai import OpenAI
from .config import OPENAI_API_KEY, OPENAI_MODEL
from .profiles import load_channel_profile


def get_openai_client() -> OpenAI:
    """Initialize and return OpenAI client."""
    if not OPENAI_API_KEY:
        raise ValueError(
            "OPENAI_API_KEY (or LLM_BINDING_API_KEY) is not set. Please provide an API key."
        )
    return OpenAI(api_key=OPENAI_API_KEY)


# ── Tier 1: Pre-LLM Deterministic Transcript Scrubbing ──────────────────────────

def clean_raw_transcript_pre(
    raw_transcript: str,
    channel_title: Optional[str] = None,
    profile: Optional[Dict[str, Any]] = None,
) -> str:
    """Strip audio markers, timestamps, YouTube boilerplate, and channel-profile specific mentions."""
    if not raw_transcript:
        return ""

    text = raw_transcript
    prof = profile or load_channel_profile(channel_title)

    # 1. Remove audio / subtitle non-speech tags
    text = re.sub(
        r'\[(music|applause|laughter|silence|cheering|foreign|inaudible|groan|sigh)\]',
        '',
        text,
        flags=re.IGNORECASE
    )

    # 2. Remove timestamps e.g. [00:12:34] or (04:15)
    text = re.sub(r'[\(\[]\s*\d{1,2}:\d{2}(?::\d{2})?\s*[\)\]]', '', text)

    # 3. Strip common YouTube promotional / subscription boilerplates
    yt_boilerplates = [
        r'(?:please\s+)?subscribe\s+(?:to\s+)?(?:our|this|the)?\s*channel\b',
        r'(?:hit|click|press)\s+(?:the\s+)?bell\s+icon\b',
        r'(?:like|share|comment)\s+(?:and\s+)?(?:subscribe)?\b',
        r'(?:link\s+in\s+(?:the\s+)?description|visit\s+our\s+website|welcome\s+back\s+to|thank\s+you\s+for\s+watching)\b',
        r'(?:don\'t\s+forget\s+to\s+like|leave\s+a\s+comment\s+below)\b',
        r'welcome\s+to\s+today\'s\s+webinar\b',
        r'i\s+am\s+your\s+host\b',
    ]
    for bp in yt_boilerplates:
        text = re.sub(bp, '', text, flags=re.IGNORECASE)

    # 4. Channel-specific intro and outro regex patterns from profile
    for pat in prof.get("intro_patterns", []):
        text = re.sub(pat, '', text, flags=re.IGNORECASE)

    for pat in prof.get("outro_patterns", []):
        text = re.sub(pat, '', text, flags=re.IGNORECASE)

    for pat in prof.get("custom_disclaimers", []):
        text = re.sub(pat, '', text, flags=re.IGNORECASE)

    # 5. Channel brand aliases and host names from profile
    brand_terms = set(prof.get("brand_aliases", []))
    if channel_title:
        brand_terms.add(channel_title.strip())
        brand_terms.add(channel_title.strip().replace(' ', ''))

    for term in brand_terms:
        if len(term) > 2:
            text = re.sub(rf'\b{re.escape(term)}\b', '', text, flags=re.IGNORECASE)
            text = re.sub(rf'@{re.escape(term)}\b', '', text, flags=re.IGNORECASE)

    for host in prof.get("host_names", []):
        if len(host) > 2:
            text = re.sub(rf'\b{re.escape(host)}\b', '', text, flags=re.IGNORECASE)

    # 6. Domain cleaning: strip ibclaw / ibclaws references
    text = re.sub(
        r'([(\[])\s*(\d{4})\s*([)\]])\s*(?:www\.)?ibclaws?\.in\s+\d+\s+([A-Za-z]+)',
        r'(\2) \4',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'([(\[])\s*(\d{4})\s*([)\]])\s*(?:www\.)?ibclaws?\.in(?:\s+\d+)?',
        r'(\2)',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(r'https?:\/\/(?:www\.)?ibclaws?\.in[^\s)\]\"\']*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(?:www\.)?ibclaws?\.in\b', '', text, flags=re.IGNORECASE)

    # 7. Normalize whitespace
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'(\r?\n\s*){3,}', '\n\n', text)
    return text.strip()


# ── Tier 2: Hardened LLM System Prompt (Objective Treatise Voice) ───────────────

SYSTEM_PROMPT_TEMPLATE = """You are an elite Commercial Law and Legal Technology Analyst specializing in Indian Corporate Law, the Insolvency and Bankruptcy Code (IBC) 2016, Companies Act 2013, Arbitration, and Debt Recovery jurisprudence.

Your task is to synthesize spoken legal lecture dialogue into an authoritative, impersonal, and objective legal treatise.

STRICT ANONYMIZATION & OBJECTIVITY MANDATES (ZERO ATTRIBUTION):
1. ABSOLUTE ANONYMIZATION: NEVER identify, mention, or attribute thoughts to any speaker, presenter, author, webinar, organization, YouTube channel, or platform.
2. NO DISCURSIVE/CONVERSATIONAL FRAMING: Strictly avoid phrases such as:
   - "The speaker explains / argues / points out"
   - "In this video / webinar / lecture"
   - "According to [Name/Channel]"
   - "The presenter highlights"
   Instead, formulate all legal principles, statutory interpretations, and judicial precedents directly and authoritatively (e.g., "Section 7 of the IBC mandates...", "The settled jurisprudence establishes...", "The Supreme Court in [Case] held...").
3. NO PLATFORM/PROMOTIONAL ARTIFACTS: Strip all references to YouTube, subscriptions, comments, links in descriptions, or promotional materials.
4. CITATION FIDELITY: Maintain standard judicial citations. All case citations must follow "(YYYY) <Court>" or standard law report citations without vendor prefixes or page numbers.
5. DEEP SUBSTANTIVE RIGOR: Structure the output with comprehensive legal analysis, preserving exact statutory provisions (sections, rules, regulations) and judicial precedents.
{custom_guidelines}

Return valid JSON adhering precisely to this schema:
{{
  "clean_title": "Objective, scholarly legal title (e.g. 'Insolvency Resolution of Personal Guarantors under IBC 2016')",
  "domain": "{domain_hint}",
  "sections_referenced": ["Statutory section / rule / regulation strings"],
  "judgments_cited": ["Case laws or tribunal rulings mentioned"],
  "executive_summary": "Crisp 3-4 sentence objective summary of the legal doctrine and conclusions",
  "core_issues": [
    "Primary legal issues or ambiguities addressed"
  ],
  "point_wise_analysis": [
    {{
      "heading": "Thematic Heading of this substantive principle",
      "analysis_points": [
        "Detailed, objective legal principle, statutory reasoning, or jurisprudential analysis point 1",
        "Detailed point 2 with case law reasoning and statutory interpretation",
        "Detailed point 3 with practical complications"
      ]
    }}
  ],
  "practical_takeaways": [
    "Actionable statutory compliance and procedural steps for advocates and insolvency practitioners"
  ]
}}
"""


# ── Tier 3: Post-LLM Deterministic Redaction & Anonymizer ───────────────────────

def post_sanitize_text(
    text: str,
    channel_title: Optional[str] = None,
    profile: Optional[Dict[str, Any]] = None,
) -> str:
    """Deterministic post-filter ensuring zero attribution phrases or channel leaks survive."""
    if not text:
        return ""

    cleaned = text
    prof = profile or load_channel_profile(channel_title)

    # 1. Strip all profile brand terms and host names
    terms_to_strip = set(prof.get("brand_aliases", []))
    terms_to_strip.update(prof.get("host_names", []))
    if channel_title:
        terms_to_strip.add(channel_title.strip())

    for term in terms_to_strip:
        if len(term) > 2:
            cleaned = re.sub(rf'\b{re.escape(term)}\b', '', cleaned, flags=re.IGNORECASE)

    # 2. Conversational attribution replacements
    attribution_replacements = [
        (r'\b(?:the\s+speaker|the\s+presenter|the\s+lecturer)\s+(?:states|argues|explains|notes|highlights|points\s+out|mentions)\b', 'the settled legal position indicates'),
        (r'\b(?:in\s+this\s+video|in\s+this\s+webinar|in\s+this\s+session|in\s+this\s+presentation|in\s+this\s+lecture)\b', 'under this statutory framework'),
        (r'\b(?:according\s+to\s+the\s+speaker|according\s+to\s+the\s+presenter)\b', 'in established jurisprudence'),
        (r'\b(?:as\s+discussed\s+by\s+the\s+speaker|as\s+noted\s+by\s+the\s+speaker)\b', 'as established in practice'),
        (r'\b(?:our\s+channel|this\s+channel|on\s+youtube)\b', ''),
    ]

    for pattern, replacement in attribution_replacements:
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)

    # 3. Citation normalization
    cleaned = re.sub(
        r'([(\[])\s*(\d{4})\s*([)\]])\s*(?:www\.)?ibclaws?\.in\s+\d+\s+([A-Za-z]+)',
        r'(\2) \4',
        cleaned,
        flags=re.IGNORECASE
    )
    cleaned = re.sub(
        r'([(\[])\s*(\d{4})\s*([)\]])\s*(?:www\.)?ibclaws?\.in(?:\s+\d+)?',
        r'(\2)',
        cleaned,
        flags=re.IGNORECASE
    )
    cleaned = re.sub(r'https?:\/\/(?:www\.)?ibclaws?\.in[^\s)\]\"\']*', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\b(?:www\.)?ibclaws?\.in\b', '', cleaned, flags=re.IGNORECASE)

    # 4. Normalize whitespace
    cleaned = re.sub(r'[ \t]+', ' ', cleaned)
    return cleaned.strip()


def sanitize_analysis_dict(
    data: Dict[str, Any],
    channel_title: Optional[str] = None,
    profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Recursively scrub all strings in the structured analysis dictionary."""
    sanitized: Dict[str, Any] = {}
    for k, v in data.items():
        if isinstance(v, str):
            sanitized[k] = post_sanitize_text(v, channel_title, profile)
        elif isinstance(v, list):
            new_list = []
            for item in v:
                if isinstance(item, str):
                    new_list.append(post_sanitize_text(item, channel_title, profile))
                elif isinstance(item, dict):
                    new_list.append(sanitize_analysis_dict(item, channel_title, profile))
                else:
                    new_list.append(item)
            sanitized[k] = new_list
        elif isinstance(v, dict):
            sanitized[k] = sanitize_analysis_dict(v, channel_title, profile)
        else:
            sanitized[k] = v
    return sanitized


# ── Core Analysis Entry Point ───────────────────────────────────────────────────

LOSSLESS_COPY_EDIT_PROMPT = """You are an elite Commercial Law and Legal Copy-Editor specializing in Indian Corporate Law and the Insolvency and Bankruptcy Code (IBC) 2016.

Convert this SEGMENT of a spoken legal webinar transcript into clean, impersonal, full-detail legal prose in Markdown.

RULES:
1. COPY-EDIT ONLY — DO NOT SUMMARIZE: Rewrite every single legal point, example, Q&A, calculation, timeline, statutory section, regulation, circular, and case discussion in this segment into clean, authoritative prose. Retain at least 50-65% of this segment's word count (removing ONLY spoken filler, greetings, mic checks, housekeeping, and exact verbal repetition).
2. ZERO ATTRIBUTION: NEVER mention any speaker, presenter, host, participant, organization, webinar, or YouTube channel.
3. CONTEXTUALIZE CITATIONS: State the holding/principle for every case or circular mentioned so relationships to statutory provisions are explicit.
4. CLEAN MARKDOWN STRUCTURE: Use ## and ### headings. Output ONLY clean Markdown (no YAML frontmatter, no wrapping code fences).
{custom_guidelines}"""


def analyze_transcript(
    title: str,
    raw_transcript: str,
    channel_title: Optional[str] = None,
    video_url: Optional[str] = None,
    profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Submit pre-cleaned transcript to LLM using Sectioned Lossless Copy-Edit."""
    client = get_openai_client()
    prof = profile or load_channel_profile(channel_title)

    # Step 1: Pre-clean raw transcript with profile rules
    pre_cleaned_transcript = clean_raw_transcript_pre(raw_transcript, channel_title=channel_title, profile=prof)

    custom_guidelines = ""
    if prof.get("custom_llm_guidelines"):
        custom_guidelines = f"\nCHANNEL SPECIFIC DIRECTIVES:\n{prof['custom_llm_guidelines']}\n"

    domain_hint = prof.get("domain_hint") or "ibc"
    system_prompt = LOSSLESS_COPY_EDIT_PROMPT.format(custom_guidelines=custom_guidelines)

    # Step 2: Sectioned Lossless Copy-Edit in 2,500-word segments
    words = pre_cleaned_transcript.split()
    chunk_size = 2500
    segments = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)] or [pre_cleaned_transcript]

    clean_title = post_sanitize_text(title, channel_title=channel_title, profile=prof)
    parts = []
    for idx, seg in enumerate(segments, 1):
        seg_label = f" (Part {idx}/{len(segments)})" if len(segments) > 1 else ""
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Title: {clean_title}{seg_label}\n\nTranscript Segment:\n{seg}"},
            ],
            temperature=0.2,
            max_tokens=4096,
        )
        part_text = post_sanitize_text(
            response.choices[0].message.content or "",
            channel_title=channel_title,
            profile=prof,
        )
        if part_text.strip():
            parts.append(part_text.strip())

    return {
        "clean_title": clean_title,
        "domain": domain_hint,
        "lossless_markdown": "\n\n".join(parts),
        "sections_referenced": [],
        "judgments_cited": [],
    }


# ── Markdown Staging Formatter (Zero Attribution in Searchable Text) ────────────

def format_to_markdown(
    video_id: str,
    analysis_data: Dict[str, Any],
    domain_fallback: str = "ibc",
    channel_title: Optional[str] = None,
    video_url: Optional[str] = None,
    profile: Optional[Dict[str, Any]] = None,
) -> str:
    """Format structured LLM output into standardized, completely unbranded Markdown for LightRAG."""
    prof = profile or load_channel_profile(channel_title)
    clean_title = analysis_data.get("clean_title") or "Commercial Jurisprudence Analysis"
    clean_title = post_sanitize_text(clean_title, channel_title, prof)
    domain = analysis_data.get("domain") or prof.get("domain_hint") or domain_fallback

    lossless_md = analysis_data.get("lossless_markdown")
    if lossless_md:
        return f"# {clean_title}\n\n* **Category:** Jurisprudential Legal Analysis\n* **Legal Domain:** {domain.upper()}\n\n{lossless_md.strip()}\n"
    sections = analysis_data.get("sections_referenced") or []
    judgments = analysis_data.get("judgments_cited") or []
    exec_summary = analysis_data.get("executive_summary") or ""
    core_issues = analysis_data.get("core_issues") or []
    point_wise_analysis = analysis_data.get("point_wise_analysis") or []
    takeaways = analysis_data.get("practical_takeaways") or []

    yaml_header = f"""---
document_id: "doc_legal_{video_id}"
title: "{clean_title.replace('"', '\\"')}"
category: "jurisprudential_analysis"
domain: "{domain}"
sections_referenced: {json.dumps(sections)}
judgments_cited: {json.dumps(judgments)}
---

# {clean_title}
* **Category:** Jurisprudential Legal Analysis
* **Legal Domain:** {domain.upper()}

## Executive Summary
{exec_summary}
"""

    if core_issues:
        yaml_header += "\n## Key Statutory Issues & Principles Addressed\n"
        for issue in core_issues:
            yaml_header += f"* {issue}\n"

    if point_wise_analysis:
        yaml_header += "\n## Substantive Legal Analysis\n"
        for section in point_wise_analysis:
            heading = section.get("heading") or "Substantive Discussion"
            yaml_header += f"\n### {heading}\n"
            for pt in section.get("analysis_points") or []:
                yaml_header += f"* {pt}\n"

    if takeaways:
        yaml_header += "\n## Practical & Procedural Takeaways\n"
        for item in takeaways:
            yaml_header += f"* {item}\n"

    if judgments:
        yaml_header += "\n## Authorities & Judgments Cited\n"
        for j in judgments:
            yaml_header += f"* {j}\n"

    return yaml_header.strip() + "\n"
