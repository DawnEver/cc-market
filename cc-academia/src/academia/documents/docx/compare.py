"""Smart tracked-changes diff via Word's native Compare engine.

Uses Word.Application.CompareDocuments to produce a real document diff
(insertions = green underline, deletions = red strikethrough, moved text
= move markers, preserved text = untouched). Formatting changes are NOT
detected, so the intentional bullet re-nesting doesn't flood the diff.
Runs in a private Word process (never the user's open Word).

Usage: academia-docx compare <original.docx> <revised.docx> <output.docx>
"""

import os

from academia.documents.docx.word import close_quietly, open_read_only, private_word


def compare(orig_path, revised_path, output_path):
    with private_word() as word:
        opened = []
        try:
            orig = open_read_only(word, os.path.abspath(orig_path))
            opened.append(orig)
            rev = open_read_only(word, os.path.abspath(revised_path))
            opened.append(rev)
            # CompareDocuments(Original, Revised, Destination=New doc,
            #   Granularity=Word, CompareFormatting=False, ...) — rest default.
            result = word.CompareDocuments(
                orig,
                rev,
                2,  # wdCompareDestinationNew
                0,  # wdGranularityWordLevel
                False,  # CompareFormatting
            )
            opened.append(result)
            result.SaveAs2(os.path.abspath(output_path))
            return output_path
        finally:
            for doc in reversed(opened):
                close_quietly(doc)
