export default function HighlightedMatch({ text, query }) {
  const value = String(text ?? "");
  const term = query.trim();
  if (!term) return value;

  const escapedTerm = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const parts = value.split(new RegExp(`(${escapedTerm})`, "gi"));
  const normalizedTerm = term.toLocaleLowerCase();
  return parts.map((part, index) => (
    part.toLocaleLowerCase() === normalizedTerm
      ? <mark className="search-match" key={index}>{part}</mark>
      : part
  ));
}
