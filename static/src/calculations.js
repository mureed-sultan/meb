/** Pure preview arithmetic. Canonical dimensions are integer thousandths of mm. */
export function roundHalfUp(value, digits = 2) {
    const factor = 10 ** digits;
    return Math.round((value + 1e-10) * factor) / factor;
}
export function parseLength(value) {
    const text = String(value).trim();
    const m = text.match(/^(?:(\d+)[ -])?(\d+)\/(\d+)$/);
    const result = m ? Number(m[1] || 0) + Number(m[2]) / Number(m[3]) : Number(text);
    if (!text || !Number.isFinite(result)) {
        throw new Error('Enter a valid length.');
    }
    return result;
}
export function toMm(value, unit = 'inch') {
    if (!['inch', 'cm', 'mm'].includes(unit)) { throw new Error('Invalid size unit.'); }
    return roundHalfUp(parseLength(value) * (unit === 'inch' ? 25.4 : unit === 'cm' ? 10 : 1), 3);
}
export function fromMm(value, unit = 'inch', digits = 3) {
    if (!['inch', 'cm', 'mm'].includes(unit)) { throw new Error('Invalid size unit.'); }
    return roundHalfUp(value / (unit === 'inch' ? 25.4 : unit === 'cm' ? 10 : 1), digits);
}
export function calculate(row, allowance = 0) {
    const l = Math.round(row.length_mm * 1000);
    const w = Math.round(row.width_mm * 1000);
    const a = Math.round(allowance * 1000);
    const nl = Number(row.edge_l1) + Number(row.edge_l2);
    const nw = Number(row.edge_w1) + Number(row.edge_w2);
    const mm1000 = row.qty * (l * nl + w * nw + a * (nl + nw));
    return { inches: Math.floor(mm1000 * 100 / 25400 + 0.5) / 100,
        feet: Math.floor(mm1000 * 100 / 304800 + 0.5) / 100 };
}
export const edgingIn = (row, allowance = 0) => calculate(row, allowance).inches;
export const edgingFt = (row, allowance = 0) => calculate(row, allowance).feet;
export function totals(rows, allowance = 0) {
    return rows.reduce((sum, row) => {
        const value = calculate(row, allowance);
        return { panels: sum.panels + row.qty, inches: roundHalfUp(sum.inches + value.inches), feet: roundHalfUp(sum.feet + value.feet) };
    }, { panels: 0, inches: 0, feet: 0 });
}

export function sheetEstimate(rows, sheetTypes, kerfMm = 5, sheetDefaults = {}) {
    const groups = new Map();
    let panels = 0;
    for (const row of rows) {
        if (!(row.length_mm > 0 && row.width_mm > 0 && Number.isInteger(row.qty) && row.qty > 0)) { continue; }
        panels += row.qty;
        const key = row.sheet_product_id || row.sheet_name?.trim().toLowerCase();
        const group = groups.get(key) || [];
        group.push(row);
        groups.set(key, group);
    }
    const byType = [...groups].map(([id, pieces]) => {
        const sheet = sheetTypes.find(item => item.id === id)
            || { ...sheetDefaults, name: pieces[0].sheet_name?.trim() || '' };
        if (!(sheet?.length > 0 && sheet?.width > 0)) {
            return { id, name: sheet?.name || '', pieces: pieces.reduce((sum, row) => sum + row.qty, 0), sheets: null, missing: true, unplaced: 0 };
        }
        const plan = packSheetCount(pieces, sheet.length, sheet.width, kerfMm, sheet.allowRotation);
        return { id, name: sheet.name, pieces: pieces.reduce((sum, row) => sum + row.qty, 0), ...plan };
    });
    return { panels, sheets: byType.every(item => item.sheets !== null)
        ? byType.reduce((sum, item) => sum + item.sheets, 0) : null, byType };
}

function packSheetCount(rows, lengthMm, widthMm, kerfMm, allowRotation) {
    const scale = 1000;
    const length = Math.round(lengthMm * scale), width = Math.round(widthMm * scale), kerf = Math.round(kerfMm * scale);
    const quantity = rows.reduce((sum, row) => sum + row.qty, 0);
    if (quantity > 2000) { return { sheets: null, tooLarge: true, unplaced: 0 }; }
    const pieces = [], unplaced = [];
    rows.forEach((row, index) => {
        const a = Math.round(row.length_mm * scale), b = Math.round(row.width_mm * scale);
        if (!((a <= length && b <= width) || (allowRotation && b <= length && a <= width))) {
            unplaced.push(row.qty);
            return;
        }
        for (let i = 0; i < row.qty; i++) { pieces.push({ a, b, index }); }
    });
    const pack = (order, split) => {
        const boards = [];
        for (const piece of order) {
            let best;
            for (let bi = 0; bi < boards.length; bi++) {
                for (let fi = 0; fi < boards[bi].free.length; fi++) {
                    const [x, y, freeLength, freeWidth] = boards[bi].free[fi];
                    const orientations = allowRotation && piece.a !== piece.b
                        ? [[piece.a, piece.b, false], [piece.b, piece.a, true]] : [[piece.a, piece.b, false]];
                    for (const [pieceLength, pieceWidth, rotated] of orientations) {
                        if (pieceLength > freeLength || pieceWidth > freeWidth) { continue; }
                        const score = [freeLength * freeWidth - pieceLength * pieceWidth,
                            Math.min(freeLength - pieceLength, freeWidth - pieceWidth), bi, fi, Number(rotated)];
                        if (!best || compare(score, best.score) < 0) { best = { score, bi, fi, pieceLength, pieceWidth }; }
                    }
                }
            }
            if (!best) {
                boards.push({ free: [[0, 0, length, width]] });
                best = { bi: boards.length - 1, fi: 0,
                    pieceLength: piece.a <= length && piece.b <= width ? piece.a : piece.b,
                    pieceWidth: piece.a <= length && piece.b <= width ? piece.b : piece.a };
            }
            const board = boards[best.bi], [x, y, freeLength, freeWidth] = board.free.splice(best.fi, 1)[0];
            const dl = Math.max(freeLength - best.pieceLength - kerf, 0);
            const dw = Math.max(freeWidth - best.pieceWidth - kerf, 0);
            const leftovers = split === 'length'
                ? [[x + best.pieceLength + kerf, y, dl, freeWidth], [x, y + best.pieceWidth + kerf, best.pieceLength, dw]]
                : [[x + best.pieceLength + kerf, y, dl, best.pieceWidth], [x, y + best.pieceWidth + kerf, freeLength, dw]];
            board.free.push(...leftovers.filter(rect => rect[2] > 0 && rect[3] > 0));
        }
        return boards;
    };
    const keys = [p => p.a * p.b, p => Math.max(p.a, p.b), p => p.a, p => p.b];
    const candidates = keys.flatMap(key => ['length', 'width'].map(split =>
        pack([...pieces].sort((a, b) => key(b) - key(a)), split)));
    const best = candidates.reduce((winner, candidate) => {
        const score = candidate.reduce((sum, board) => sum + board.free.reduce((area, rect) => area + rect[2] ** 2 * rect[3] ** 2, 0), 0);
        const winnerScore = winner.reduce((sum, board) => sum + board.free.reduce((area, rect) => area + rect[2] ** 2 * rect[3] ** 2, 0), 0);
        return candidate.length < winner.length || (candidate.length === winner.length && score > winnerScore) ? candidate : winner;
    });
    return { sheets: best.length, unplaced: unplaced.reduce((sum, qty) => sum + qty, 0) };
}

const compare = (a, b) => {
    for (let i = 0; i < a.length; i++) { if (a[i] !== b[i]) { return a[i] - b[i]; } }
    return 0;
};
