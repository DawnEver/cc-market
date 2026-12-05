"""lint-prose spelling-variant check, positive and negative."""

from __future__ import annotations

from academia.check.prose_spelling import spelling
from academia.check.prose_state import prepare

from .prose_configs import COMMON, FULL, has


def test_spelling_british_flags_american_spellings_with_line_and_suggestion():
    st = prepare(COMMON)
    h = spelling(
        "First line here.\nWe analyze the color of the modeled fiber at the center.\n",
        "british",
        st,
    )
    assert [f"{x['line']}:{x['word']}>{x['suggest']}" for x in h] == [
        "2:analyze>analyse",
        "2:color>colour",
        "2:modeled>modelled",
        "2:fiber>fibre",
        "2:center>centre",
    ]
    w = [
        f"{x['word']}>{x['suggest']}"
        for x in spelling(
            "Normalization and optimized behavior. Gray analog toward the millimeters, labeled and traveled, canceled.\n",
            "british",
            st,
        )
    ]
    for x in [
        "Normalization>Normalisation",
        "optimized>optimised",
        "behavior>behaviour",
        "Gray>Grey",
        "analog>analogue",
        "toward>towards",
        "millimeters>millimetres",
        "labeled>labelled",
        "traveled>travelled",
        "canceled>cancelled",
    ]:
        assert x in w, x


def test_spelling_american_flags_british_spellings_exception_words_never_flagged():
    st = prepare(COMMON)
    w = [
        f"{x['word']}>{x['suggest']}"
        for x in spelling(
            "We analyse the colour of the modelled fibre at the centre, normalised towards the grey analogue programme of 3 metres.\n",
            "american",
            st,
        )
    ]
    for x in [
        "analyse>analyze",
        "colour>color",
        "modelled>modeled",
        "fibre>fiber",
        "centre>center",
        "normalised>normalized",
        "towards>toward",
        "grey>gray",
        "analogue>analog",
        "programme>program",
        "metres>meters",
    ]:
        assert x in w, x
    assert (
        spelling("The size and prize seize the capsized maize; resized meshes.\n", "british", st)
        == []
    )
    assert (
        spelling(
            "We advise, exercise and comprise; a surprise revised the premise, otherwise precise noise rises and the analyses compromise.\n",
            "american",
            st,
        )
        == []
    )


def test_spelling_ignores_code_citations_comments_maths_and_bibliography_but_reads_captions():
    st = prepare(COMMON)
    src = r"""\begin{center}\color{gray}\scriptsize
\usepackage[usenames]{xcolor}\definecolor{mygray}{gray}{0.5}
\includegraphics[width=\linewidth]{fig/color_center.pdf}
As shown~\cite{optimization_center} in Fig.~\ref{fig:color}\label{sec:behavior}. % the color center
\[ x_{center} \] and $c_{color}$ hold.
\begin{equation}
  P_{behavior} = 0
\end{equation}"""
    assert spelling(src, "british", st) == []
    assert (
        spelling(
            "\\begin{thebibliography}{9}\n\\bibitem{a} A. B, Optimization of color.\n\\end{thebibliography}",
            "british",
            st,
        )
        == []
    )
    assert [x["word"] for x in spelling("\\caption{The gray center line.}", "british", st)] == [
        "gray",
        "center",
    ]


def test_spelling_variant_from_the_project_profile_none_disables_it():
    assert has(
        "The frame color changes with the load torque at this point.\n",
        "mech.spelling-variant",
        FULL,
    )
    assert not has(
        "The frame color changes with the load torque at this point.\n", "mech.spelling-variant"
    )


# ---- rule checks: positive and negative ----
