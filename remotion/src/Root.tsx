import { Composition } from "remotion";
import { Intro, Outro, PauseCard, QuizCard, RepeatCard, ReplayTitle, WordCard, cardMetadata } from "./Cards";
import { Banner, Cover } from "./Cover";

// İzleyici bölümlerinin kartları (29 Ekim); Studio'da önizleme için örnek değerler.
const ENGAGEMENT = [
  { id: "SiraSende", component: RepeatCard },
  { id: "DurDusun", component: PauseCard },
  { id: "Quiz", component: QuizCard },
  { id: "HizliTekrar", component: ReplayTitle },
];

// Uygulama (backend/app/cards.py) her kartı props JSON ile render eder; genişlik, yükseklik ve süre props'tan gelir.
export const RemotionRoot = () => {
  return (
    <>
      <Composition
        id="Acilis"
        component={Intro}
        durationInFrames={72}
        fps={24}
        width={1920}
        height={1080}
        calculateMetadata={cardMetadata}
        defaultProps={{
          title: "Max Won't Share His Ice Cream",
          level: "A2",
          channel: "Puddlebys Slow English",
          color: "#7B1FE8",
          words: [],
          width: 1920,
          height: 1080,
        }}
      />
      <Composition
        id="KelimeKarti"
        component={WordCard}
        durationInFrames={240}
        fps={24}
        width={1920}
        height={1080}
        calculateMetadata={cardMetadata}
        defaultProps={{
          title: "",
          level: "A2",
          channel: "Puddlebys Slow English",
          color: "#7B1FE8",
          words: [
            { word: "share", example: "Can you share, Max?" },
            { word: "ice cream", example: "Ice cream! Ice cream!" },
            { word: "line", example: "Wait in line, please." },
            { word: "fair", example: "Hey! Not fair!" },
          ],
          width: 1920,
          height: 1080,
        }}
      />
      <Composition
        id="Kapanis"
        component={Outro}
        durationInFrames={108}
        fps={24}
        width={1920}
        height={1080}
        calculateMetadata={cardMetadata}
        defaultProps={{
          title: "",
          level: "A2",
          channel: "Puddlebys Slow English",
          color: "#7B1FE8",
          words: [],
          width: 1920,
          height: 1080,
          next_hook: "Who is knocking on the door?",
          vote: { question: "What should happen next?", a: "Rose visits us", b: "Muffin runs away again" },
        }}
      />
      <Composition
        id="Kapak"
        component={Cover}
        durationInFrames={1}
        fps={24}
        width={1280}
        height={720}
        calculateMetadata={({ props }) => ({ width: props.width, height: props.height })}
        defaultProps={{
          image: "",
          text: "A monster?!",
          channel: "StoryNest English",
          level: "A2",
          episode: 2,
          color: "#7B1FE8",
          width: 1280,
          height: 720,
        }}
      />
      <Composition
        id="Banner"
        component={Banner}
        durationInFrames={1}
        fps={24}
        width={2560}
        height={1440}
        defaultProps={{
          image: "",
          title: "Puddle Street English",
          tagline: "Slow English Stories for A2 Learners",
          color: "#7B1FE8",
        }}
      />
      {ENGAGEMENT.map(({ id, component }) => (
        <Composition
          key={id}
          id={id}
          component={component}
          durationInFrames={120}
          fps={24}
          width={1920}
          height={1080}
          calculateMetadata={cardMetadata}
          defaultProps={{
            title: "",
            level: "A2",
            channel: "Puddlebys Slow English",
            color: "#7B1FE8",
            words: [],
            width: 1920,
            height: 1080,
            line: "Can I have some?",
            question: "What will Ellie do?",
            seconds: 4,
            quiz: [
              { question: "Where does Muffin run?", options: ["To the park", "To the dark house", "To school"], answer: 1 },
              { question: "Who opens the door?", options: ["Rose", "Sam", "Max"], answer: 0 },
              { question: "What does Rose give them?", options: ["Cookies", "A hat", "A ball"], answer: 0 },
            ],
          }}
        />
      ))}
    </>
  );
};
