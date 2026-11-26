



//





import { closeServerInstances, currentInstanceFromLocation } from "../features/console/closeInstance";
import { router } from "../router";
import { useServersStore } from "../stores/servers";


export function installServerRemovalSync(): void {
  useServersStore.subscribe((state, prev) => {
    for (const gone of prev.servers) {
      if (state.servers.some((item) => item.id === gone.id)) {
        continue;
      }
      closeServerInstances(gone.id, currentInstanceFromLocation(router.state.location), (to) => {
        void router.navigate(to);
      });
    }
  });
}
