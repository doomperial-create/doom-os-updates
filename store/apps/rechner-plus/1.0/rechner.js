// Rechner Plus: kleiner Taschenrechner fuer DOOM OS
const reihen = [
  ['C', '\u00b1', '%', '\u00f7'],
  ['7', '8', '9', '\u00d7'],
  ['4', '5', '6', '-'],
  ['1', '2', '3', '+'],
  ['x\u00b2', '0', ',', '=']
];
let eingabe = '0', speicher = null, op = null, neu = true;
const verlauf = [];

function zahl(s) { return parseFloat(s.replace(',', '.')); }
function text(n) {
  if (!isFinite(n)) return 'Fehler';
  let s = String(Math.round(n * 1e6) / 1e6);
  return s.replace('.', ',');
}
function zeigen() {
  document.getElementById('anzeige').textContent = eingabe;
  document.getElementById('formel').textContent = speicher !== null && op ? text(speicher) + ' ' + op : '\u00a0';
}
function rechne(a, o, b) {
  switch (o) {
    case '+': return a + b;
    case '-': return a - b;
    case '\u00d7': return a * b;
    case '\u00f7': return b === 0 ? NaN : a / b;
  }
  return b;
}
function merke(zeile) {
  verlauf.unshift(zeile);
  if (verlauf.length > 8) verlauf.pop();
  const ul = document.getElementById('verlauf');
  ul.innerHTML = '';
  verlauf.forEach(z => { const li = document.createElement('li'); li.textContent = z; ul.appendChild(li); });
}
function taste(t) {
  if (/[0-9]/.test(t)) {
    eingabe = neu || eingabe === '0' ? t : eingabe + t;
    neu = false;
  } else if (t === ',') {
    if (neu) { eingabe = '0,'; neu = false; }
    else if (!eingabe.includes(',')) eingabe += ',';
  } else if (t === 'C') {
    eingabe = '0'; speicher = null; op = null; neu = true;
  } else if (t === '\u00b1') {
    eingabe = text(-zahl(eingabe));
  } else if (t === '%') {
    const b = zahl(eingabe);
    eingabe = text(speicher !== null ? speicher * b / 100 : b / 100);
  } else if (t === 'x\u00b2') {
    const a = zahl(eingabe);
    eingabe = text(a * a);
    merke(text(a) + '\u00b2 = ' + eingabe);
    neu = true;
  } else if (t === '=') {
    if (op !== null && speicher !== null) {
      const b = zahl(eingabe);
      const r = rechne(speicher, op, b);
      merke(text(speicher) + ' ' + op + ' ' + text(b) + ' = ' + text(r));
      eingabe = text(r); speicher = null; op = null; neu = true;
    }
  } else {
    if (op !== null && !neu) eingabe = text(rechne(speicher, op, zahl(eingabe)));
    speicher = zahl(eingabe); op = t; neu = true;
  }
  zeigen();
}
document.addEventListener('DOMContentLoaded', () => {
  const box = document.getElementById('tasten');
  reihen.forEach(r => {
    const zeile = document.createElement('p');
    r.forEach(t => {
      const b = document.createElement('button');
      b.textContent = '\u00a0' + t + '\u00a0';
      if (t === '=') b.className = 'gleich';
      else if (!/[0-9,]/.test(t)) b.className = 'op';
      b.addEventListener('click', () => taste(t));
      zeile.append(b, ' ');
    });
    box.appendChild(zeile);
  });
  zeigen();
});
