// ÖTV muaf fiyat hesabının motor seçeneğine göre doğruluğunu sınar.
//
// Kaynak: excel_vlookup_api.py içindeki satır içi JavaScript. Ağır Python
// bağımlılıkları (pandas, pdfplumber) kurulmadan, yalnızca Node ile çalışır.
// Diğer markaların oran çözümü değişmemeli; vergi sınıfı doğrulanmamış Dacia
// satırında muaf fiyat gösterilmemelidir.

'use strict';

const fs = require('fs');
const path = require('path');

const sourcePath = path.join(__dirname, '..', 'excel_vlookup_api.py');
const source = fs.readFileSync(sourcePath, 'utf8').replace(/\r\n?/g, '\n');
const failures = [];

function check(condition, message) {
  if (!condition) {
    failures.push(message);
  }
}

function grabFunction(name) {
  const match = source.match(new RegExp('function ' + name + '\\(v\\)\\{[^\\n]*\\}'));
  check(match !== null, name + '() fonksiyonu bulunamadı.');
  return match ? match[0] : null;
}

const rateSource = grabFunction('otvRateFor');
const exemptSource = grabFunction('exemptPrice');

let api = null;
if (rateSource && exemptSource) {
  // eslint-disable-next-line no-new-func
  api = new Function(
    'return (function(){' +
      rateSource + '\n' +
      exemptSource + '\n' +
      'return {otvRateFor: otvRateFor, exemptPrice: exemptPrice};' +
      '})()'
  )();
}

function expectExempt(vehicle, expected, label) {
  const actual = api.exemptPrice(vehicle);
  check(
    actual === expected,
    label + ': muaf fiyat ' + String(expected) + ' bekleniyordu, ' + String(actual) + ' bulundu.'
  );
}

if (api) {
  // 1) Diğer markaların hesapları değişmeden aynı kalmalı.
  expectExempt(
    { brand: 'Togg', model: 'T10X', price: 1800000 },
    1440000,
    'Togg T10X'
  );
  expectExempt(
    { brand: 'Renault', model: 'Clio', price: 1400000 },
    800000,
    'Renault Clio'
  );
  expectExempt(
    { brand: 'Fiat', model: 'Egea Sedan', price: 1100000 },
    628571,
    'Fiat Egea Sedan'
  );
  expectExempt(
    { brand: 'Toyota', model: 'Corolla', price: 1500000 },
    857143,
    'Toyota Corolla'
  );

  // 2) Sunucudan gelen doğrulanmış oran kullanılmalı (Dacia mild hybrid).
  expectExempt(
    { brand: 'Dacia', model: 'STRIKER', price: 2099000, otv_rate: 0.8, tax_verified: true },
    1166111,
    'Dacia Journey Mild Hybrid'
  );

  // 3) Vergi sınıfı doğrulanamadıysa muaf fiyat gösterilmemeli.
  check(
    api.exemptPrice(
      { brand: 'Dacia', model: 'STRIKER', price: 2249000, otv_rate: null, tax_verified: false }
    ) === null,
    'Doğrulanmamış Dacia full hybrid için muaf fiyat üretildi.'
  );
  // otv_rate dolu gelse bile doğrulanmadı işareti önceliklidir.
  check(
    api.exemptPrice(
      { brand: 'Dacia', model: 'STRIKER', price: 2249000, otv_rate: 0.8, tax_verified: false }
    ) === null,
    'tax_verified=false satırında otv_rate kullanıldı.'
  );
  // Oran alanı olmayan Dacia satırı eski davranışla (varsayılan dilim) hesaplanır.
  check(
    api.exemptPrice({ brand: 'Dacia', model: 'SANDERO', price: 1390000 }) === 794286,
    'Oran alanı olmayan Dacia satırı varsayılan dilimle hesaplanmadı.'
  );
}

// 4) Arayüz doğrulanamayan sınıfı açıkça bildirmeli ve yeni alanları kaçırmalı.
check(
  source.includes('v.tax_verified===false'),
  'Doğrulanmamış vergi sınıfı kontrolü bulunamadı.'
);
check(
  source.includes('price-value price-unverified'),
  'Doğrulanamadı fiyat biçimi bulunamadı.'
);
check(source.includes('Doğrulanamadı'), 'Arayüzde "Doğrulanamadı" metni yok.');
check(source.includes('vehicleSpecsHTML'), 'Motor/hibrit bilgisi satırı bulunamadı.');
for (const field of ['engine_cc', 'hybrid_type', 'tax_note']) {
  check(
    source.includes('esc(v.' + field),
    'v.' + field + ' alanı esc() ile kaçırılmıyor.'
  );
}

if (failures.length) {
  console.error('ÖTV fiyat kontrolü BAŞARISIZ:');
  for (const failure of failures) {
    console.error(' - ' + failure);
  }
  process.exit(1);
}

console.log('ÖTV fiyat ve vergi sınıfı kontrolü geçti (' + sourcePath + ').');
