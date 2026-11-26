import { useEffect } from "react";
import { Outlet, useLocation } from "react-router";

import { ConsoleShell } from "../features/console/ConsoleShell";
import { OpenSessionModal } from "../features/open-session/OpenSessionModal";
import { rememberConsoleLocation } from "../features/settings/returnPath";
import { activeFixture } from "../lib/fixture";





export function AppShell() {
  const location = useLocation();




  useEffect(() => {
    rememberConsoleLocation(location);
  }, [location]);
  const fixtureName = activeFixture();
  const blankBehind = fixtureName === "s1" || fixtureName === "s1-1" || fixtureName === "s1-2";

  if (blankBehind) {
    return (
      <div style={{ height: "100%" }}>
        <OpenSessionModal />
      </div>
    );
  }

  return (
    <div style={{ height: "100%" }}>
      {


}
      <ConsoleShell />
      <Outlet />
      <OpenSessionModal />
    </div>
  );
}
