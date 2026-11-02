import { AbsoluteFill, Img } from "remotion";

// YouTube kapağı ve kanal görselleri (29 Ekim). Görsel FLUX ile ayrı çizilir (backend/app/thumbs.py); burada yazı
// katmanı eklenir. Rakiplerden farkımız: yazı karakterin ağzından çıkan konuşma balonunda, köşede bölüm etiketi.
// 2 Kasım: başarılı rakiplerin hepsinde en büyük yazı "Slow English"; sol altta dev sarı yazı olarak eklendi.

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
  return unit * Math.min(1.0, 6.0 / Math.max(longest, text.length / 2.2));
};

const Bubble = ({ text, unit }: { text: string; unit: number }) => (
  <div
    style={{
      position: "absolute",
      left: unit * 0.35,
      top: unit * 1.35,
      width: unit * 4.6,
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

export type BannerProps = { image: string; title: string; tagline: string; color: string };

// YouTube kanal banner'ı 2560x1440; her cihazda görünen güvenli alan ortadaki 1546x423. Yazı onun sol yarısında,
// karakterler (FLUX görselinde sağda) sağ yarıda.
export const Banner = ({ image, title, tagline, color }: BannerProps) => {
  const safe = { left: (2560 - 1546) / 2, top: (1440 - 423) / 2, width: 1546, height: 423 };
  return (
    <AbsoluteFill style={{ background: INK }}>
      <Img src={image} style={{ width: "100%", height: "100%", objectFit: "cover", filter: "saturate(1.2)" }} />
      <AbsoluteFill style={{ background: "linear-gradient(90deg, rgba(26,11,61,0) 15%, rgba(26,11,61,0.55) 35%, rgba(26,11,61,0.35) 55%, rgba(26,11,61,0) 70%)" }} />
      <div
        style={{
          position: "absolute",
          left: safe.left + 20,
          top: safe.top,
          width: safe.width * 0.58,
          height: safe.height,
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
          fontFamily: FONT,
        }}
      >
        <div style={{ color: YELLOW, fontSize: 118, lineHeight: 1.0, textShadow: `0 8px 0 ${INK}`, WebkitTextStroke: `4px ${INK}` }}>
          {title}
        </div>
        <div
          style={{
            marginTop: 26,
            alignSelf: "flex-start",
            background: color,
            color: "white",
            fontSize: 40,
            padding: "10px 26px",
            borderRadius: 22,
            border: `4px solid ${INK}`,
          }}
        >
          {tagline}
        </div>
      </div>
    </AbsoluteFill>
  );
};

export const Cover = ({ image, text, channel, level, episode, color, height }: CoverProps) => {
  const unit = height / 7.2; // 720p'de 100 px
  return (
    <AbsoluteFill style={{ background: INK }}>
      <Img src={image} style={{ width: "100%", height: "100%", objectFit: "cover", filter: "saturate(1.25) contrast(1.08)" }} />
      {/* sol alt köşeyi hafif karart: dev yazı okunsun */}
      <AbsoluteFill style={{ background: "radial-gradient(ellipse at 0% 100%, rgba(26,11,61,0.6) 0%, rgba(26,11,61,0) 55%)" }} />
      <div style={{ position: "absolute", left: unit * 0.35, top: unit * 0.3, display: "flex", gap: unit * 0.15 }}>
        <Chip bg="white" fg={color} unit={unit}>
          {level} LEVEL
        </Chip>
        {episode ? (
          <Chip bg={YELLOW} fg={INK} unit={unit}>
            EP {episode}
          </Chip>
        ) : null}
      </div>
      {text ? <Bubble text={text} unit={unit} /> : null}
      <div style={{ position: "absolute", left: unit * 0.3, bottom: unit * 0.22, fontFamily: FONT }}>
        <div
          style={{
            color: YELLOW,
            fontSize: unit * 1.1,
            lineHeight: 0.95,
            WebkitTextStroke: `${unit * 0.06}px ${INK}`,
            paintOrder: "stroke fill",
            textShadow: `0 ${unit * 0.08}px 0 ${INK}`,
            rotate: "-3deg",
          }}
        >
          Slow English
        </div>
        <div style={{ marginTop: unit * 0.12, display: "flex" }}>
          <Chip bg={color} fg="white" unit={unit}>
            {channel}
          </Chip>
        </div>
      </div>
    </AbsoluteFill>
  );
};
