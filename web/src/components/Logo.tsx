import full from "../assets/argus-full.svg";
import word from "../assets/argus-word.svg";
import short from "../assets/argus-a.svg";
import working from "../assets/argus-working.svg";

/** The Horizon logo: a sunrise and waves inside the letters.
 *  full: the whole word in full detail, for big places. word: the same with fewer waves, for small ones.
 *  short: the A. working: the A with rolling waves (the picture animates itself). */
const ART = { full, word, short, working };

export function Logo({ kind = "short", className }: { kind?: keyof typeof ART; className?: string }) {
  return <img src={ART[kind]} alt="" draggable={false} className={className} />;
}
