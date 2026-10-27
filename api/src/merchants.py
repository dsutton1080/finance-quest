"""Presentation-only merchant labels; never used as matching/rule identities."""
import re


def display_name(value: str | None) -> str:
    name = re.sub(r'\s+', ' ', value or '').strip()
    # Plaid's Zelle descriptors surround the recipient with posting metadata.
    # Restrict cleanup to this known wrapper so unrelated merchant names survive.
    match = re.fullmatch(r'Zelle(?: Hard Post)? (?:- )?Zelle (?:Db|Cr) (.+?) Zelle (?:Debit|Credit)', name, re.I)
    if match:
        recipient = re.split(r'\s+Zelle (?:Db|Cr)\s+', match.group(1), flags=re.I)[0]
        return 'Zelle · ' + recipient.title()
    name = re.sub(r'\s+www(?:\.|\s+)[a-z0-9-]+(?:\.|\s+)(?:com|net|org)\b.*$', '', name, flags=re.I).strip()
    return name or 'Unknown merchant'
