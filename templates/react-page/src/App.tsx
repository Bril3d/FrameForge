import { Page, Section, Text } from "./components/registry";

export default function App() {
  return (
    <Page
      maxWidth="7xl"
      padding="md"
      tokens={{
        surface: "white",
        accent: "indigo",
        radius: "md",
        fontFamily: "sans",
        density: "comfortable",
        themeMode: "light",
      }}
    >
      <Section id="placeholder" background="surface" spacing="lg">
        <Text content="FrameForge Template" variant="h1" tone="default" align="left" />
      </Section>
    </Page>
  );
}
