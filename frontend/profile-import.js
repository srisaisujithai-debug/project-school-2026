"use strict";

(() => {
  function knownInputs(profile = {}, fields = []) {
    const names = new Set(fields.map(field => field.name));
    return Object.fromEntries(Object.entries(profile).filter(([name]) => names.has(name)));
  }

  function payloadWithHiddenFields(fields, visibleNames, imported = {}) {
    const names = new Set(fields.map(field => field.name));
    const visible = new Set(visibleNames);
    const payload = Object.fromEntries(fields.map(field => [field.name, null]));
    for (const [name, value] of Object.entries(imported)) {
      if (names.has(name) && !visible.has(name)) payload[name] = value;
    }
    return payload;
  }

  const api = {knownInputs, payloadWithHiddenFields};
  globalThis.CreditLensProfileImport = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})();
