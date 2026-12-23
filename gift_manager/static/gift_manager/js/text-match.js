/**
 * Text matching for the type-to-filter selectors: finds what the user typed anywhere in a label,
 * ignoring case, accents and repeated spaces, and tells which parts of the label matched.
 */
(function (window) {
    "use strict";

    // Letters that Unicode does not decompose into a base letter and an accent
    const SPECIAL_LETTERS = {
        œ: "oe",
        æ: "ae",
        ß: "ss",
        ø: "o",
        đ: "d",
        ł: "l",
        ı: "i",
        "’": "'",
        "‘": "'",
    };

    function foldCharacter(character) {
        const lower = character.toLowerCase();
        return (SPECIAL_LETTERS[lower] || lower)
            .normalize("NFD")
            .replace(/\p{M}/gu, "")
            .replace(/\s/g, " ");
    }

    /**
     * Fold a text for comparison, keeping for each folded character the range [start, end[ of the
     * original text it comes from (a folded text may be shorter or longer than the original).
     */
    function fold(text) {
        let folded = "";
        const ranges = [];
        let position = 0;
        for (const character of text) {
            const start = position;
            position += character.length;
            const foldedCharacter = foldCharacter(character);
            if (foldedCharacter === "" && ranges.length) {
                // A combining accent belongs to the letter before it
                ranges[ranges.length - 1].end = position;
            }
            for (let index = 0; index < foldedCharacter.length; index += 1) {
                ranges.push({ start: start, end: position });
            }
            folded += foldedCharacter;
        }
        return { text: folded, ranges: ranges };
    }

    /**
     * Find every occurrence of the query in the label.
     * @returns {Array<[number, number]>|null} the ranges of the label that match: none for a blank
     *     query, which matches every label, or null when the label does not match.
     */
    function findRanges(label, query) {
        const needle = fold(query).text.trim().replace(/ +/g, " ");
        if (!needle) return [];

        const haystack = fold(label);
        const found = [];
        let index = haystack.text.indexOf(needle);
        while (index !== -1) {
            const last = index + needle.length - 1;
            found.push([haystack.ranges[index].start, haystack.ranges[last].end]);
            index = haystack.text.indexOf(needle, last + 1);
        }
        return found.length ? found : null;
    }

    window.TextMatch = { findRanges: findRanges };
})(window);
