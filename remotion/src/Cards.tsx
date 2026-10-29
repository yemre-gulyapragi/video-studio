import type { CalculateMetadataFunction } from "remotion";
import { AbsoluteFill, Easing, Img, Sequence, interpolate, useCurrentFrame, useVideoConfig } from "remotion";

export type Word = { word: string; example: string };
export type QuizItem = { question: string; options: string[]; answer: number };
export type Vote = { question: string; a: string; b: string };

export type CardProps = {
  title: string;
  level: string;
  channel: string;
  color: string;
  words: Word[];
  width: number;
  height: number;
  // İzleyici bölümleri (29 Ekim). image: durdurulan karenin data URI'si; seconds: Sıra sende kartının süresi.
  line?: string;
  question?: string;
  image?: string;
  seconds?: number;
  quiz?: QuizItem[];
  vote?: Vote | null;
  next_hook?: string;
};

const FONT = '"Arial Rounded MT Bold", "Arial Black", Arial, sans-serif';
const YELLOW = "#FFD21F";
const MAX_WORDS = 10;
const WORD_SECONDS = 1.6;
const HEADER_SECONDS = 1.5;

const QUIZ_HEADER = 1.5;
const QUIZ_THINK = 5; // geri sayım
const QUIZ_ANSWER = 2; // doğru cevap yeşil yanar
const PAUSE_SECONDS = 5;

// Kart süreleri (saniye). backend/app/cards.py süreyi videodan okur, burada tek kaynak.
const cardSeconds = (id: string, p: CardProps) => {
  switch (id) {
    case "Acilis":
      return 3;
    case "Kapanis":
      return p.vote || p.next_hook ? 8 : 4.5;
    case "SiraSende":
      return p.seconds ?? 4;
    case "DurDusun":
      return PAUSE_SECONDS;
    case "Quiz":
      return QUIZ_HEADER + (p.quiz?.length ?? 0) * (QUIZ_THINK + QUIZ_ANSWER);
    case "HizliTekrar":
      return 2.5;
    default:
      return HEADER_SECONDS + Math.min(p.words.length, MAX_WORDS) * WORD_SECONDS + 1.5;
  }
};

export const cardMetadata: CalculateMetadataFunction<CardProps> = ({ props, compositionId }) => ({
  width: props.width,
  height: props.height,
  durationInFrames: Math.round(cardSeconds(compositionId, props) * 24),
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

export const Outro = (props: CardProps) => {
  const { channel, color, width, height, level, vote, next_hook } = props;
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const unit = Math.min(width, height) / 10;
  if (vote || next_hook) {
    return <OutroVote {...props} />;
  }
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

// --- İzleyici bölümleri (29 Ekim): Sıra sende, Dur ve düşün, mini test, normal hızda tekrar, oylama ---

// Durdurulan kare bulanık ve karartılmış arka plan olur; kare yoksa kanal rengi.
const Still = ({ image, color }: { image?: string; color: string }) =>
  image ? (
    <AbsoluteFill>
      <Img src={image} style={{ width: "100%", height: "100%", objectFit: "cover", filter: "blur(14px) brightness(0.45)" }} />
    </AbsoluteFill>
  ) : (
    <Background color={color} />
  );

const Chip = ({ text, unit, bg, fg }: { text: string; unit: number; bg: string; fg: string }) => (
  <div style={{ background: bg, color: fg, padding: `${unit * 0.15}px ${unit * 0.5}px`, borderRadius: unit * 0.3, fontSize: unit * 0.55 }}>
    {text}
  </div>
);

// relative: Background absolute katmanda; içerik onun altında kaybolmasın (video 9 kapanış hatası).
const Column = ({ children, maxWidth }: { children: React.ReactNode; maxWidth?: number }) => (
  <div style={{ position: "relative", display: "flex", flexDirection: "column", alignItems: "center", maxWidth }}>{children}</div>
);

const bigText = (unit: number, color: string, opacity: number, width: number) => ({
  marginTop: unit * 0.5,
  maxWidth: width * 0.85,
  textAlign: "center" as const,
  color,
  fontSize: unit * 1.0,
  lineHeight: 1.15,
  textShadow: "0 6px 0 #1A0B3D",
  opacity,
});

// Sıra sende: hikaye durur, izleyici repliği yüksek sesle tekrarlar; alttaki çubuk süreyi gösterir.
export const RepeatCard = ({ line, image, color, width, height, seconds }: CardProps) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const unit = Math.min(width, height) / 10;
  const bar = interpolate(frame, [0.8 * fps, (seconds ?? 4) * fps], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", fontFamily: FONT }}>
      <Still image={image} color={color} />
      <Column>
        <div style={{ scale: pop(frame, 0, fps) }}>
          <Chip text="YOUR TURN! SAY IT 🗣️" unit={unit} bg={YELLOW} fg="#1A0B3D" />
        </div>
        <div style={bigText(unit, "white", pop(frame, 0.3 * fps, fps), width)}>“{line}”</div>
        <div style={{ marginTop: unit * 0.6, width: width * 0.4, height: unit * 0.12, background: "#ffffff33", borderRadius: unit }}>
          <div style={{ width: `${bar * 100}%`, height: "100%", background: YELLOW, borderRadius: unit }} />
        </div>
      </Column>
    </AbsoluteFill>
  );
};

// Dur ve düşün: sürprizden hemen önce soru ve geri sayım.
export const PauseCard = ({ question, image, color, width, height }: CardProps) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const unit = Math.min(width, height) / 10;
  const left = Math.max(1, Math.ceil(PAUSE_SECONDS - 1 - frame / fps));
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", fontFamily: FONT }}>
      <Still image={image} color={color} />
      <Column>
        <div style={{ scale: pop(frame, 0, fps) }}>
          <Chip text="PAUSE AND THINK 🤔" unit={unit} bg="white" fg={color} />
        </div>
        <div style={bigText(unit, YELLOW, pop(frame, 0.3 * fps, fps), width)}>{question}</div>
        <div style={{ marginTop: unit * 0.5, color: "white", fontSize: unit * 1.2, opacity: frame > fps ? 1 : 0 }}>{left}</div>
      </Column>
    </AbsoluteFill>
  );
};

const QuizQuestion = ({ item, n, total, unit, color, width }: { item: QuizItem; n: number; total: number; unit: number; color: string; width: number }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const reveal = frame >= QUIZ_THINK * fps;
  const left = Math.max(1, Math.ceil(QUIZ_THINK - frame / fps));
  return (
    <Column>
      <div style={{ color: "white", opacity: 0.8, fontSize: unit * 0.45 }}>
        Question {n} of {total}
      </div>
      <div style={{ ...bigText(unit, "white", 1, width), marginTop: unit * 0.25, fontSize: unit * 0.8, scale: pop(frame, 0, fps) }}>
        {item.question}
      </div>
      <div style={{ marginTop: unit * 0.5, display: "flex", flexDirection: "column", gap: unit * 0.22, width: width * 0.6 }}>
        {item.options.map((o, i) => {
          const right = reveal && i === item.answer;
          return (
            <div
              key={i}
              style={{
                display: "flex",
                gap: unit * 0.3,
                alignItems: "center",
                background: right ? "#2EC27E" : "white",
                color: right ? "white" : color,
                opacity: reveal && !right ? 0.4 : pop(frame, (0.4 + i * 0.25) * fps, fps),
                padding: `${unit * 0.12}px ${unit * 0.35}px`,
                borderRadius: unit * 0.25,
                fontSize: unit * 0.55,
              }}
            >
              <span>{"ABC"[i]}</span>
              <span>{o}</span>
              {right ? <span style={{ marginLeft: "auto" }}>✔</span> : null}
            </div>
          );
        })}
      </div>
      <div style={{ marginTop: unit * 0.4, color: YELLOW, fontSize: unit * 0.7, opacity: reveal ? 0 : 1 }}>{left}</div>
    </Column>
  );
};

export const QuizCard = ({ quiz, color, width, height, level }: CardProps) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const unit = Math.min(width, height) / 10;
  const items = quiz ?? [];
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", fontFamily: FONT }}>
      <Background color={color} />
      <Badge level={level} color={color} size={unit} />
      <Sequence durationInFrames={Math.round(QUIZ_HEADER * fps)} layout="none">
        <Column>
          <div style={{ color: YELLOW, fontSize: unit * 1.1, scale: pop(frame, 0, fps), textShadow: "0 8px 0 #1A0B3D" }}>Quick Quiz! ✏️</div>
        </Column>
      </Sequence>
      {items.map((item, i) => (
        <Sequence
          key={i}
          from={Math.round((QUIZ_HEADER + i * (QUIZ_THINK + QUIZ_ANSWER)) * fps)}
          durationInFrames={Math.round((QUIZ_THINK + QUIZ_ANSWER) * fps)}
          layout="none"
        >
          <QuizQuestion item={item} n={i + 1} total={items.length} unit={unit} color={color} width={width} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};

// Normal hızda tekrar başlığı; ardından bir sahne gerçek konuşma hızında oynar.
export const ReplayTitle = ({ color, width, height, level }: CardProps) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const unit = Math.min(width, height) / 10;
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", fontFamily: FONT }}>
      <Background color={color} />
      <Badge level={level} color={color} size={unit} />
      <Column>
        <div style={{ color: YELLOW, fontSize: unit * 1.1, scale: pop(frame, 0, fps), textShadow: "0 8px 0 #1A0B3D" }}>Now at real speed! ⚡</div>
        <div style={{ marginTop: unit * 0.4, color: "white", fontSize: unit * 0.6, opacity: pop(frame, 0.5 * fps, fps) }}>Can you understand it?</div>
      </Column>
    </AbsoluteFill>
  );
};

// Kapanış: gelecek bölüm merakı ve A/B oylaması (yorumlara yazılır), sonra abone ol.
const OutroVote = ({ channel, color, width, height, level, vote, next_hook }: CardProps) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const unit = Math.min(width, height) / 10;
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", fontFamily: FONT }}>
      <Background color={color} />
      <Badge level={level} color={color} size={unit} />
      <Column maxWidth={width * 0.88}>
        {next_hook ? (
          <div style={{ color: YELLOW, fontSize: unit * 0.65, textAlign: "center", scale: pop(frame, 0, fps) }}>NEXT TIME: {next_hook}</div>
        ) : null}
        {vote ? (
          <>
            <div style={{ marginTop: unit * 0.5, color: "white", fontSize: unit * 0.6, textAlign: "center", opacity: pop(frame, 0.8 * fps, fps) }}>
              {vote.question}
            </div>
            <div style={{ marginTop: unit * 0.35, display: "flex", gap: unit * 0.5 }}>
              {[vote.a, vote.b].map((t, i) => (
                <div
                  key={i}
                  style={{
                    background: "white",
                    color,
                    padding: `${unit * 0.15}px ${unit * 0.4}px`,
                    borderRadius: unit * 0.25,
                    fontSize: unit * 0.5,
                    scale: pop(frame, (1.4 + i * 0.3) * fps, fps),
                  }}
                >
                  {"AB"[i]}: {t}
                </div>
              ))}
            </div>
            <div style={{ marginTop: unit * 0.35, color: "white", fontSize: unit * 0.45, opacity: pop(frame, 2.2 * fps, fps) }}>
              Write A or B in the comments! 👇
            </div>
          </>
        ) : null}
        <div
          style={{
            marginTop: unit * 0.6,
            background: "#E62117",
            color: "white",
            padding: `${unit * 0.2}px ${unit * 0.6}px`,
            borderRadius: unit * 0.3,
            fontSize: unit * 0.6,
            scale: pop(frame, 3 * fps, fps),
          }}
        >
          SUBSCRIBE
        </div>
      </Column>
      <Footer channel={channel} unit={unit} />
    </AbsoluteFill>
  );
};
