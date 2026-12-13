"""
Pure-Python natural-language choice, confirmation, and menu matching helpers.
Allows conversational human inputs ("i do quest whisper of the sunken star",
"sure, reroll it", "buy a healing potion") alongside fast numeric shortcuts
without spending extra LLM tokens.
"""
import difflib
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set


_DEFAULT_STOP_WORDS: Set[str] = {
    "i", "im", "i'm", "id", "i'd", "ill", "i'll", "want", "wanna", "gonna",
    "will", "would", "could", "can", "like", "love", "please", "pls",
    "let", "lets", "let's", "me", "we", "us", "go", "do", "does", "did",
    "take", "accept", "pick", "choose", "select", "try", "start", "begin",
    "embark", "enter", "play", "be", "become", "buy", "purchase", "get",
    "grab", "sell", "trade", "drop", "use", "read", "look", "check", "see",
    "at", "to", "for", "of", "on", "in", "into", "from", "with", "by", "about",
    "a", "an", "the", "my", "this", "that", "one", "some", "any",
    "quest", "quests", "contract", "job", "mission", "bounty", "item", "gear",
    "world", "realm", "class", "hero", "character", "option", "choice",
}

_ORDINALS: Dict[str, int] = {
    "first": 1, "1st": 1,
    "second": 2, "2nd": 2,
    "third": 3, "3rd": 3,
    "fourth": 4, "4th": 4,
    "fifth": 5, "5th": 5,
    "sixth": 6, "6th": 6,
    "seventh": 7, "7th": 7,
    "eighth": 8, "8th": 8,
    "ninth": 9, "9th": 9,
    "tenth": 10, "10th": 10,
    "eleventh": 11, "11th": 11,
    "twelfth": 12, "12th": 12,
}

_EXPLICIT_NUM_RE = re.compile(
    r"^(?:(?:quest|option|choice|item|world|class|hero|chapter|ch\.?|number|no\.?|"
    r"pick|choose|select|take|accept|buy|sell|get|play|do|start|go(?:\s+to)?)\s+)*"
    r"#?(\d+)(?:\s+(?:please|pls))?$",
    re.IGNORECASE,
)

_CANCEL_PHRASES: Set[str] = {
    "0", "back", "go back", "return", "cancel", "leave", "step away",
    "nevermind", "never mind", "nothing", "none", "exit", "done",
    "quit", "q", "bye", "goodbye", "walk away", "no thanks",
    "im good", "i'm good", "forget it", "skip", "pass", "ill pass", "i'll pass",
}

_YES_WORDS: Set[str] = {
    "y", "yes", "yeah", "yea", "yep", "yup", "sure", "ok", "okay", "alright",
    "reroll", "spend", "use", "proceed", "continue", "embark", "accept",
    "confirm", "agree", "recap", "hear", "play", "overwrite", "replace",
    "definitely", "absolutely", "affirmative",
}

_NO_WORDS: Set[str] = {
    "n", "no", "nah", "nope", "never", "dont", "don't", "not", "skip",
    "pass", "save", "keep", "hold", "wait", "later", "decline", "cancel",
    "back", "leave", "refuse", "stop", "stay",
}


def _norm_tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def _singular(tok: str) -> str:
    if len(tok) > 3 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def parse_yes_no(
    raw: str,
    default: Optional[bool] = None,
    accept_digits: bool = True,
) -> Optional[bool]:
    """
    Interprets natural human confirmations/declines alongside `y/n`.
    Respects negation ("no, keep it", "don't use") before affirmative checks.
    Returns True, False, or `default` (when blank) / None (when unrecognized).
    """
    cleaned = re.sub(r"[!.,?]+", " ", str(raw or "").strip().lower()).strip()
    if not cleaned:
        return default

    if accept_digits:
        if cleaned == "1":
            return True
        if cleaned == "0":
            return False

    if "why not" in cleaned:
        return True

    tokens = _norm_tokens(cleaned)
    tok_set = set(tokens)

    # Check explicit negatives / hold phrases first so "don't spend it" -> False.
    if tok_set & _NO_WORDS:
        return False

    if (tok_set & _YES_WORDS) or any(
        phrase in cleaned for phrase in ("do it", "let's go", "lets go", "go ahead", "roll again", "try again", "count me in")
    ):
        return True

    return None


def is_cancel_phrase(raw: str) -> bool:
    """Returns True if the user naturally asked to cancel, leave, or go back."""
    cleaned = re.sub(r"[!.,?]+", " ", str(raw or "").strip().lower()).strip()
    if not cleaned:
        return False
    if cleaned in _CANCEL_PHRASES or cleaned.startswith((
        "nevermind", "never mind", "forget it", "no thanks", "no thank you",
        "i'm good", "im good", "all good", "that's all", "thats all", "nothing else",
    )):
        return True
    toks = _norm_tokens(cleaned)
    cancel_vocab = {
        "i", "im", "i'm", "ill", "i'll", "will", "want", "to", "just", "rather",
        "go", "back", "leave", "cancel", "return", "step", "away", "stay", "here",
        "please", "never", "mind", "no", "thanks", "thank", "you", "pass", "skip",
        "good", "fine", "set", "all", "done", "for", "now", "today",
    }
    if toks and set(toks) <= cancel_vocab:
        if any(w in toks for w in ("back", "leave", "cancel", "return", "nevermind", "away", "no", "pass", "skip")):
            return True
    return False


def _token_match_score(q_tok: str, c_tok: str) -> float:
    if q_tok == c_tok or _singular(q_tok) == _singular(c_tok):
        return 1.0
    if len(q_tok) >= 4 and len(c_tok) >= 4:
        if c_tok.startswith(q_tok) or q_tok.startswith(c_tok):
            return 0.85
    return 0.0


def match_numbered_choice(
    raw: str,
    items: Sequence[Any],
    label_fn: Optional[Callable[[Any], str]] = None,
    extra_fn: Optional[Callable[[Any], Iterable[str]]] = None,
    stop_words: Optional[Set[str]] = None,
    min_score: float = 0.55,
) -> Dict[str, Any]:
    """
    Matches either a menu index (`6`, `#6`, `sixth`) OR natural-language name/phrase
    (`i do quest whisper of the sunken star`, `buy healing potion`) against `items`.

    Returns:
      {"status": "match", "index": int}
      {"status": "cancel"}
      {"status": "empty"}
      {"status": "out_of_range", "number": int}
      {"status": "ambiguous", "indices": List[int]}
      {"status": "nomatch"}
    """
    text = str(raw or "").strip()
    if not text:
        return {"status": "empty"}

    if is_cancel_phrase(text):
        return {"status": "cancel"}

    # 1. Explicit number or #N
    m_num = _EXPLICIT_NUM_RE.match(text)
    if not m_num:
        m_hash = re.search(r"#(\d+)\b", text)
        m_num = m_hash
    if m_num:
        val = int(m_num.group(1))
        if val == 0:
            return {"status": "cancel"}
        if 1 <= val <= len(items):
            return {"status": "match", "index": val - 1}
        return {"status": "out_of_range", "number": val}

    # 2. English ordinal ("first", "third one", "6th")
    raw_toks = _norm_tokens(text)
    for t in raw_toks:
        if t in _ORDINALS:
            val = _ORDINALS[t]
            if 1 <= val <= len(items):
                return {"status": "match", "index": val - 1}
            return {"status": "out_of_range", "number": val}

    # 3. Clean natural-language phrase
    sw = _DEFAULT_STOP_WORDS | (stop_words or set())
    q_tokens = [t for t in raw_toks if t not in sw and len(t) >= 2]
    if not q_tokens:
        return {"status": "nomatch"}
    q_phrase = " ".join(q_tokens)

    if label_fn is None:
        label_fn = lambda x: x.get("name", str(x)) if isinstance(x, dict) else str(x)

    scored: List[tuple] = []
    for idx, item in enumerate(items):
        lbl_raw = str(label_fn(item) or "")
        lbl_norm = " ".join(_norm_tokens(lbl_raw))
        lbl_content_toks = [t for t in _norm_tokens(lbl_raw) if t not in sw]
        lbl_content = " ".join(lbl_content_toks) or lbl_norm

        best = 0.0
        # Exact full or stripped label match
        if q_phrase == lbl_norm or q_phrase == lbl_content:
            best = 1.0
        else:
            # Whole-word/substring containment
            if len(q_phrase) >= 4 and (q_phrase in lbl_norm or q_phrase in lbl_content):
                # Prefer tighter candidate coverage so "healing potion" beats "greater healing potion"
                ratio = len(q_tokens) / max(1, len(lbl_content_toks))
                best = max(best, 0.88 + 0.10 * min(1.0, ratio))
            elif len(lbl_content) >= 4 and lbl_content in q_phrase:
                best = max(best, 0.92)

            # Token overlap score across candidate content tokens
            if lbl_content_toks:
                hit_sum = sum(
                    max((_token_match_score(qt, ct) for ct in lbl_content_toks), default=0.0)
                    for qt in q_tokens
                )
                q_cov = hit_sum / len(q_tokens)
                c_cov = hit_sum / len(lbl_content_toks)
                if q_cov > 0:
                    best = max(best, 0.75 * q_cov + 0.25 * c_cov)

            # Typo tolerance via SequenceMatcher on content string
            seq_ratio = difflib.SequenceMatcher(None, q_phrase, lbl_content).ratio()
            if seq_ratio >= 0.72:
                best = max(best, seq_ratio * 0.90)

            # Secondary aliases/tags (e.g. item id or quest description hints) at lower weight
            if extra_fn is not None and best < 0.75:
                for alias in extra_fn(item) or ():
                    a_toks = [t for t in _norm_tokens(str(alias)) if t not in sw]
                    if not a_toks:
                        continue
                    a_hits = sum(
                        max((_token_match_score(qt, ct) for ct in a_toks), default=0.0)
                        for qt in q_tokens
                    )
                    if a_hits > 0:
                        best = max(best, (a_hits / len(q_tokens)) * 0.68)

        if best >= min_score:
            scored.append((best, idx))

    if not scored:
        return {"status": "nomatch"}

    scored.sort(key=lambda x: x[0], reverse=True)
    top_score, top_idx = scored[0]

    # Ambiguity check when player gives a broad word matching multiple choices equally well
    near_ties = [idx for sc, idx in scored if top_score < 0.96 and (top_score - sc) <= 0.04]
    if len(near_ties) > 1:
        return {"status": "ambiguous", "indices": near_ties[:3]}

    return {"status": "match", "index": top_idx}
