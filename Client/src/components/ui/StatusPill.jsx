import Badge from "./Badge.jsx";
import { statusMeta } from "../../utils/formatters.js";

export default function StatusPill({ status, className = "" }) {
  const meta = statusMeta(status);
  return (
    <Badge tone={meta.tone} className={className}>
      <span aria-hidden="true">{meta.glyph}</span>
      <span>{meta.label}</span>
    </Badge>
  );
}
