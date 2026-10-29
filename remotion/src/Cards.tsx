import type { CalculateMetadataFunction } from "remotion";
import { AbsoluteFill, Easing, Sequence, interpolate, useCurrentFrame, useVideoConfig } from "remotion";

export type Word = { word: string; example: string };

export type CardProps = {
  title: string;
  level: string;
  channel: string;
  color: string;
  words: Word[];
  width: number;
  height: number;
};

const FONT = '"Arial Rounded MT Bold", "Arial Black", Arial, sans-serif';
const YELLOW = "#FFD21F";
const MAX_WORDS = 10;
const WORD_SECONDS = 1.6;
const HEADER_SECONDS = 1.5;

// Kart süreleri (saniye). backend/app/cards.py süreyi videodan okur, burada tek kaynak.
const cardSeconds = (id: string, words: number) =>
  id === "Acilis" ? 3 : id === "Kapanis" ? 4.5 : HEADER_SECONDS + Math.min(words, MAX_WORDS) * WORD_SECONDS + 1.5;

export const cardMetadata: CalculateMetadataFunction<CardProps> = ({ props, compositionId }) => ({
  width: props.width,
  height: props.height,
  durationInFrames: Math.round(cardSeconds(compositionId, props.words.length) * 24),
});

const pop = (frame: number, start: number, fps: number) =>
  interpolate(frame, [start, start + 0.5 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.34, 1.56, 0.64, 1),
  });

const Background = ({ color }: { color: string }) => (
  <AbsoluteFill style={{ background: `radial-gradient(circle at 50% 35%, ${color}, #1A0B3D 85%)` }} />
);

const Badge = ({ level, color, size }: { level: string; color: string; size: number }) => (
  <div
    style={{
      position: "absolute",
      top: size * 0.6,
      left: size * 0.6,
      padding: `${size * 0.15}px ${size * 0.35}px`,
      background: "white",
      color,
      fontFamily: FONT,
      fontSize: size * 0.55,
      borderRadius: size * 0.25,
    }}
  >
    {level} LEVEL
  </div>
);

const Footer = ({ channel, unit }: { channel: string; unit: number }) => (
  <div style={{ position: "absolute", bottom: unit * 0.6, color: "white", opacity: 0.8, fontSize: unit * 0.4 }}>
    {channel}
  </div>
);

export const Intro = ({ title, level, channel, color, width, height }: CardProps) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const unit = Math.min(width, height) / 10;
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", fontFamily: FONT }}>
      <Background color={color} />
      <Badge level={level} color={color} size={unit} />
      <div style={{ color: YELLOW, fontSize: unit * 1.3, textShadow: "0 8px 0 #1A0B3D", scale: pop(frame, 0, fps) }}>
        Slow English
      </div>
      <div
        style={{
          marginTop: unit * 0.4,
          maxWidth: width * 0.85,
          textAlign: "center",
          color: "white",
          fontSize: unit * 0.7,
          lineHeight: 1.2,
          opacity: pop(frame, 0.5 * fps, fps),
          translate: interpolate(frame, [0.5 * fps, 1 * fps], ["0px 40px", "0px 0px"], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          }),
        }}
      >
        {title}
      </div>
      <Footer channel={channel} unit={unit} />
    </AbsoluteFill>
  );
};

const WordRow = ({ word, example, unit, color }: Word & { unit: number; color: string }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = pop(frame, 0, fps);
  return (
    <div
      style={{
        display: "flex",
        alignItems: "baseline",
        gap: unit * 0.35,
        opacity: Math.min(t, 1),
        translate: `${(1 - t) * -60}px 0px`,
      }}
    >
      <span
        style={{
          background: "white",
          color,
          padding: `${unit * 0.06}px ${unit * 0.25}px`,
          borderRadius: unit * 0.18,
          fontSize: unit * 0.5,
          whiteSpace: "nowrap",
        }}
      >
        {word}
      </span>
      <span style={{ color: "white", fontSize: unit * 0.36 }}>{example}</span>
    </div>
  );
};

export const WordCard = ({ level, color, words, width, height }: CardProps) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const shown = words.slice(0, MAX_WORDS);
  const vertical = height > width;
  // Video 9: yatayda 9 kelime tek sütuna sığmadı, sonuncusu ekran altında kesildi. 6'dan fazlası iki sütun.
  const twoColumns = shown.length > 6 && !vertical;
  const unit = Math.min(width, height) / (twoColumns ? 11 : 10);
  return (
    <AbsoluteFill style={{ fontFamily: FONT, padding: unit * 0.8, paddingTop: unit * 1.8 }}>
      <Background color={color} />
      <Badge level={level} color={color} size={Math.min(width, height) / 10} />
      <div style={{ color: YELLOW, fontSize: unit * 0.85, marginBottom: unit * 0.4, scale: pop(frame, 0, fps) }}>
        Words in this video
      </div>
      <div
        style={{
          display: "grid",
          gridAutoFlow: "column",
          gridTemplateRows: `repeat(${twoColumns ? Math.ceil(shown.length / 2) : shown.length}, auto)`,
          gridTemplateColumns: twoColumns ? "1fr 1fr" : "1fr",
          gap: `${unit * 0.22}px ${unit * 0.5}px`,
        }}
      >
        {shown.map((w, i) => (
          <Sequence key={i} from={Math.round((HEADER_SECONDS + i * WORD_SECONDS) * fps)} layout="none">
            <WordRow word={w.word} example={w.example} unit={unit} color={color} />
          </Sequence>
        ))}
      </div>
    </AbsoluteFill>
  );
};

export const Outro = ({ channel, color, width, height, level }: CardProps) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const unit = Math.min(width, height) / 10;
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", fontFamily: FONT }}>
      <Background color={color} />
      <Badge level={level} color={color} size={unit} />
      <div style={{ color: "white", fontSize: unit * 0.9, scale: pop(frame, 0, fps) }}>Great job!</div>
      {/* relative: Background absolute katmanda; static kalan satır opacity 1 olunca onun altında kayboluyordu (video 9). */}
      <div
        style={{
          position: "relative",
          color: "white",
          fontSize: unit * 0.5,
          marginTop: unit * 0.3,
          opacity: pop(frame, 0.6 * fps, fps),
        }}
      >
        You listened to a whole story in English.
      </div>
      <div
        style={{
          marginTop: unit * 0.7,
          background: "#E62117",
          color: "white",
          padding: `${unit * 0.2}px ${unit * 0.6}px`,
          borderRadius: unit * 0.3,
          fontSize: unit * 0.6,
          scale: pop(frame, 1.4 * fps, fps),
        }}
      >
        SUBSCRIBE
      </div>
      <Footer channel={channel} unit={unit} />
    </AbsoluteFill>
  );
};
