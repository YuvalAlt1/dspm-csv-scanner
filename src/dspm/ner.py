"""Optional name detection in free text with a spaCy model.

The rules only know common first names. A named entity recognition (NER) model uses the sentence
instead, so it also finds uncommon ones. It is much slower, so it only sees sentence-like cells in
which the rules found no name.
"""

import re
from importlib.util import find_spec
from typing import Dict, Iterable, List

from .detectors import Confidence, DataType, Match, mask_name
from .headers import HeaderHints

DEFAULT_MODEL = "en_core_web_md"
BATCH_SIZE = 256
_CHUNK = 10000  # Characters. Longer texts are split to limit memory.
_WORD = re.compile(r"[^\W\d_]{2,}")
_NAME = re.compile(r"[^\W\d_][^\W\d_ .'\u2019-]*(?:[ .'\u2019-]{1,2}[^\W\d_]+)*\.?")


class ModelNotInstalled(Exception):
    """spaCy or its model is missing."""


def needs_model(text: str, hints: HeaderHints, matches: Iterable[Match]) -> bool:
    if hints.strong_name or hints.not_name or not any(c.isupper() for c in text):
        return False
    if any(m.data_type is DataType.PERSON_NAME for m in matches):
        return False
    return len(_WORD.findall(text)) >= 3


class NameModel:
    """Finds names with spaCy. The model is loaded on first use, because that takes seconds."""

    def __init__(self, name: str = DEFAULT_MODEL):
        self._name = name
        self._nlp = None
        if find_spec("spacy") is None or find_spec(name) is None:
            raise self._not_installed()

    def _not_installed(self) -> ModelNotInstalled:
        return ModelNotInstalled(
            "Name detection with NER needs extra packages. Install them with:\n"
            '  python -m pip install ".[ner]"\n'
            "  python -m spacy download {}".format(self._name)
        )

    def _load(self) -> None:
        try:
            import spacy

            self._nlp = spacy.load(
                self._name, exclude=["tagger", "parser", "attribute_ruler", "lemmatizer"]
            )
        except (ImportError, OSError) as e:
            raise self._not_installed() from e

    def find(self, texts: List[str]) -> List[List[Match]]:
        """Returns the names found in each text. Repeated texts are only processed once."""
        if self._nlp is None:
            self._load()
        chunks = [
            (text[i:i + _CHUNK], text)
            for text in dict.fromkeys(texts)
            for i in range(0, len(text), _CHUNK)
        ]
        found: Dict[str, List[Match]] = {text: [] for text in texts}
        for doc, text in self._nlp.pipe(chunks, as_tuples=True, batch_size=64):
            for entity in doc.ents:
                if entity.label_ == "PERSON" and _NAME.fullmatch(entity.text):
                    masked = mask_name(entity.text)
                    found[text].append(Match(DataType.PERSON_NAME, Confidence.MEDIUM, masked))
        return [found[text] for text in texts]
