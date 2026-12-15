'use strict';
// The real qr.cjs refuses values over 2048 characters; this double does the same. It does not draw a
// QR code: it records what it was asked to encode, in the module (lastValue) and in the SVG itself
// (data-value, percent-encoded), so a test that only sees the Cockpit page's JSON can still check
// what the QR holds.
module.exports = {
  qrSvg: value => {
    module.exports.lastValue = value;
    if (typeof value !== 'string' || value.length > 2048) throw new Error('invalid QR value');
    return `<svg data-len="${value.length}" data-value="${encodeURIComponent(value)}"/>`;
  },
};
