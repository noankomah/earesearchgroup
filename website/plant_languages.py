"""Language/name rows stored in Plant.local_names without a schema change.

Catalog sources, checked 2026-12-03:
https://glottolog.org/glottolog/language.map.html?country=GH
https://bgl.gov.gh/institutional-memory/

The Ghana country catalog includes cross-border languages. The Bureau's familiar
Twi/Fante labels are included as well. This is a practical selection list, not a
claim that every language has a published orthography. Other preserves names in
languages and dialects outside the catalog; existing free text is never discarded.
"""
from django import forms
from django.forms import BaseFormSet, formset_factory


GHANA_LANGUAGE_NAMES = tuple(sorted({
    "Abron", "Adangbe", "Adamorobe Sign Language", "Adele", "Ahanta", "Akan",
    "Akuapem Twi", "American Sign Language", "Animere", "Anufo", "Anyin", "Asante Twi",
    "Avatime", "Awutu", "Bimoba", "Bissa", "Bondoukou Kulango", "Boro", "Bouna Kulango",
    "Buli", "Chakali", "Chala", "Cherepon", "Chumburung", "Dagaare", "Dagbani", "Dangme",
    "Deg", "Delo", "Dompo", "Dwang", "Ewe", "Fante", "Farefare", "Ga", "Ghanaian Pidgin English",
    "Ghanaian Sign Language", "Gikyode", "Gonja", "Gua", "Hanga", "Igo", "Ikpana", "Ikposo",
    "Jwira-Pepesa", "Kabiyé", "Kamara", "Kantosi", "Kasem", "Konkomba", "Konni", "Kplang",
    "Krache", "Kusaal", "Lama", "Larteh", "Lelemi", "Ligbi", "Lobi", "Maasina Fulfulde",
    "Malba Birifor", "Mampruli", "Moba", "Mossi", "Mpra", "Nabit", "Nafanan", "Nanabin Sign Language",
    "Nawdm", "Nawuri", "Nchumbulu", "Ngangam", "Nkami", "Nkonya", "Northern Dagara",
    "Ntcham", "Nterato", "Nyangbo", "Nzema", "Okwa", "Paasaal", "Safaliba", "Sehwi",
    "Sekpele", "Selee", "Sissala of Burkina Faso", "Siwu", "Southern Birifor", "Southern Nuni",
    "Tafi", "Tampulma", "Tem", "Tumulung Sisaala", "Tuwuli", "Twi", "Vagla", "Wali", "Wasa", "Western Sisaala",
}, key=str.casefold))
OTHER_LANGUAGE = "__other__"
LANGUAGE_CHOICES = [("", "Choose language"), *((name, name) for name in GHANA_LANGUAGE_NAMES), (OTHER_LANGUAGE, "Other language / existing text")]
_LANGUAGE_LOOKUP = {name.casefold(): name for name in GHANA_LANGUAGE_NAMES}
_LANGUAGE_LOOKUP.update({"adangme": "Dangme", "nzima": "Nzema", "buli (ghana)": "Buli", "wali (ghana)": "Wali", "central dagaare": "Dagaare", "lama (togo)": "Lama"})


class LocalNameRows(list):
    """Keep the exact original text when a user saves other plant fields."""
    def __init__(self, values, original_text):
        super().__init__(values)
        self.original_text = original_text


def parse_local_names(text):
    text = text or ""
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        label, colon, name = line.partition(":")
        if colon:
            language = _LANGUAGE_LOOKUP.get(label.strip().casefold(), OTHER_LANGUAGE)
            rows.append({"language": language, "custom_language": label.strip() if language == OTHER_LANGUAGE else "", "name": name.strip(), "legacy_text": line})
        else:
            rows.append({"language": OTHER_LANGUAGE, "custom_language": "", "name": line, "legacy_text": line})
    return LocalNameRows(rows, text)


class LocalNameForm(forms.Form):
    language = forms.ChoiceField(choices=LANGUAGE_CHOICES, required=False, label="Language")
    name = forms.CharField(required=False, label="Plant name", strip=False)
    custom_language = forms.CharField(required=False, label="Other language", widget=forms.TextInput(attrs={"placeholder": "Language or dialect"}))
    legacy_text = forms.CharField(required=False, strip=False, widget=forms.HiddenInput())

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("DELETE"):
            return cleaned
        # Older records may contain comments or incomplete labels. Leaving a
        # historical row untouched must not block changes elsewhere in a plant.
        legacy = self.initial.get("legacy_text", "")
        if legacy and not any(field in self.changed_data for field in ("language", "custom_language", "name")):
            return cleaned
        language, name = cleaned.get("language"), cleaned.get("name", "")
        if not language and not name.strip() and not cleaned.get("custom_language"):
            return cleaned
        if not language:
            self.add_error("language", "Choose the language for this name.")
        if not name.strip():
            self.add_error("name", "Enter the plant name in this language.")
        if language == OTHER_LANGUAGE and not cleaned.get("custom_language") and not (legacy and ":" not in legacy):
            self.add_error("custom_language", "Enter the language or dialect.")
        return cleaned


class BaseLocalNameFormSet(BaseFormSet):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("prefix", "localnames")
        self.original_text = getattr(kwargs.get("initial"), "original_text", None)
        super().__init__(*args, **kwargs)


LocalNameFormSet = formset_factory(LocalNameForm, formset=BaseLocalNameFormSet, extra=1, can_delete=True, max_num=50, validate_max=True, absolute_max=50)


def serialize_local_names(formset):
    """Call after is_valid(); untouched legacy text remains byte-for-byte intact."""
    if not formset.is_valid():
        raise ValueError("Validate local-name rows before saving them.")
    if formset.original_text is not None and not any(form.has_changed() for form in formset):
        return formset.original_text
    lines = []
    for form in formset:
        data = form.cleaned_data
        if not data or data.get("DELETE"):
            continue
        # Keep an untouched historical row's formatting and free-text wording.
        if form.initial.get("legacy_text") and not any(field in form.changed_data for field in ("language", "custom_language", "name")):
            lines.append(form.initial["legacy_text"])
            continue
        if not data.get("name", "").strip():
            continue
        language, name = data.get("language"), data["name"].strip()
        if language == OTHER_LANGUAGE:
            custom = data.get("custom_language", "").strip()
            lines.append(f"{custom}: {name}" if custom else name)
        elif language:
            lines.append(f"{language}: {name}")
    return "\n".join(lines)
