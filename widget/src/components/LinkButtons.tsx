import { ExternalLink } from "lucide-react";
import { isApiLink, type ApiContactAction, type ChatMeta } from "../api/types";

type Props = {
  meta: ChatMeta | null;
};

export function LinkButtons({ meta }: Props) {
  if (!meta) return null;
  const links = Object.entries(meta.links).filter((entry) => isApiLink(entry[1]));
  const contacts = meta.contact ?? [];
  if (links.length === 0 && contacts.length === 0) return null;

  return (
    <nav className="answer-links" aria-label="Contact and related links">
      {contacts.map((contact) => (
        <ContactActionLink contact={contact} key={contact.kind} />
      ))}
      {links.map(([key, link]) => (
        <a
          className="answer-link"
          href={link.url}
          key={key}
          rel="noopener noreferrer"
          target="_blank"
        >
          {link.label}
          <ExternalLink aria-hidden="true" size={14} />
        </a>
      ))}
    </nav>
  );
}

function ContactActionLink({ contact }: { contact: ApiContactAction }) {
  const external = contact.kind === "whatsapp";
  return (
    <a
      className="answer-link"
      href={contact.url}
      rel={external ? "noopener noreferrer" : undefined}
      target={external ? "_blank" : undefined}
    >
      {contact.label}
      {external && <ExternalLink aria-hidden="true" size={14} />}
    </a>
  );
}
