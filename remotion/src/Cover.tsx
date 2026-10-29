import { AbsoluteFill, Img } from "remotion";

// YouTube kapağı ve kanal görselleri (29 Ekim). Görsel FLUX ile ayrı çizilir (backend/app/thumbs.py); burada yazı
// katmanı eklenir. Rakiplerden farkımız: yazı karakterin ağzından çıkan konuşma balonunda, köşede bölüm etiketi.

export type CoverProps = {
  image: string; // data URI
  text: string; // konuşma balonu (en çok 4 kelime)
  channel: string;
  level: string;
  episode: number;
  color: string;
  width: number;
  height: number;
};

const FONT = '"Arial Rounded MT Bold", "Arial Black", Arial, sans-serif';
const YELLOW = "#FFD21F";
const INK = "#1A0B3D";

// Uzun metinde yazı küçülür; tek kelime dev, dört kelime iki satır.
const bubbleFont = (text: string, unit: number) => {
  const longest = Math.max(...text.split(/\s+/).map((w) => w.length), 1);
  return unit * Math.min(1.25, 7.2 / Math.max(longest, text.length / 2.2));
};

const Bubble = ({ text, unit }: { text: string; unit: number }) => (
  <div
    style={{
      position: "absolute",
      left: unit * 0.35,
      top: unit * 1.15,
      width: unit * 5.4,
      rotate: "-4deg",
      filter: `drop-shadow(0 ${unit * 0.08}px 0 ${INK})`,
    }}
  >
    <div
      style={{
        background: "white",
        border: `${unit * 0.09}px solid ${INK}`,
        borderRadius: unit * 0.7,
        padding: `${unit * 0.3}px ${unit * 0.35}px`,
        textAlign: "center",
        fontFamily: FONT,
        fontSize: bubbleFont(text, unit),
        lineHeight: 1.02,
        color: INK,
        textTransform: "uppercase",
      }}
    >
      {text}
    </div>
    {/* kuyruk: sağa, karakterin yüzüne doğru */}
    <div
      style={{
        position: "absolute",
        right: -unit * 0.55,
        top: "55%",
        width: 0,
        height: 0,
        borderTop: `${unit * 0.32}px solid transparent`,
        borderBottom: `${unit * 0.32}px solid transparent`,
        borderLeft: `${unit * 0.75}px solid ${INK}`,
      }}
    />
    <div
      style={{
        position: "absolute",
        right: -unit * 0.38,
        top: `calc(55% + ${unit * 0.12}px)`,
        width: 0,
        height: 0,
        borderTop: `${unit * 0.2}px solid transparent`,
        borderBottom: `${unit * 0.2}px solid transparent`,
        borderLeft: `${unit * 0.5}px solid white`,
      }}
    />
  </div>
);

const Chip = ({ children, bg, fg, unit }: { children: React.ReactNode; bg: string; fg: string; unit: number }) => (
  <div
    style={{
      background: bg,
      color: fg,
      fontFamily: FONT,
      fontSize: unit * 0.42,
      padding: `${unit * 0.08}px ${unit * 0.25}px`,
      borderRadius: unit * 0.18,
      border: `${unit * 0.05}px solid ${INK}`,
      whiteSpace: "nowrap",
    }}
  >
    {children}
  </div>
);

export const Cover = ({ image, text, channel, level, episode, color, height }: CoverProps) => {
  const unit = height / 7.2; // 720p'de 100 px
  return (
    <AbsoluteFill style={{ background: INK }}>
      <Img src={image} style={{ width: "100%", height: "100%", objectFit: "cover", filter: "saturate(1.25) contrast(1.08)" }} />
      {/* sol tarafı hafif karart: balon ve etiketler okunsun */}
      <AbsoluteFill style={{ background: "linear-gradient(90deg, rgba(26,11,61,0.45) 0%, rgba(26,11,61,0) 45%)" }} />
      <div style={{ position: "absolute", left: unit * 0.35, top: unit * 0.3, display: "flex", gap: unit * 0.15 }}>
        <Chip bg={YELLOW} fg={INK} unit={unit}>
          SLOW ENGLISH
        </Chip>
        <Chip bg="white" fg={color} unit={unit}>
          {level}
        </Chip>
      </div>
      {text ? <Bubble text={text} unit={unit} /> : null}
      <div style={{ position: "absolute", left: unit * 0.35, bottom: unit * 0.3, display: "flex", gap: unit * 0.15 }}>
        <Chip bg={color} fg="white" unit={unit}>
          {channel}
        </Chip>
        {episode ? (
          <Chip bg={YELLOW} fg={INK} unit={unit}>
            EP {episode}
          </Chip>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};
