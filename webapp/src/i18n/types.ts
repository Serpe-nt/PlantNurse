// One catalog entry: a text, or its plural forms (en: one, other; uk: one, few, many).
export type PluralForms = Partial<Record<'one' | 'few' | 'many' | 'other', string>>;
export type Entry = string | PluralForms;
