import { Composition } from "remotion";
import { Intro, Outro, WordCard, cardMetadata } from "./Cards";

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
        }}
      />
    </>
  );
};
