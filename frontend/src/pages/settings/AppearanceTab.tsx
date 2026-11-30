import BackgroundSection from "./appearance/BackgroundSection";
import FontSection from "./appearance/FontSection";
import MotionSection from "./appearance/MotionSection";
import NavBarSection from "./appearance/NavBarSection";
import PanelsSection from "./appearance/PanelsSection";
import TabBarSection from "./appearance/TabBarSection";
import ThemeSection from "./appearance/ThemeSection";
import CustomCssSection from "./CustomCssSection";
import { useAppearanceState } from "./useAppearanceState";

export default function AppearanceTab() {
  const appearance = useAppearanceState();

  return (
    <>
      <ThemeSection appearance={appearance} />
      <FontSection appearance={appearance} />
      <BackgroundSection appearance={appearance} />
      <MotionSection appearance={appearance} />
      <PanelsSection />
      <NavBarSection />
      <TabBarSection />
      <CustomCssSection />
    </>
  );
}
