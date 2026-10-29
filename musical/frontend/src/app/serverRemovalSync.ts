// 服务器删除联动（会话页多实例正式方案 §4.3 规则表「服务器删除」行）：
// 监听服务器清单 store——清单里消失的服务器，其全部实例关闭（清草稿、抽屉
// 归属清理、卸载注册表条目；各实例卸载副作用随之退订 + 清时间线数据），
// 当前路由指向被删服务器时导航到剩余最近使用实例（无则空白草稿页）。
//
// 装在应用启动级（main.tsx，渲染前注册一次），不挂在控制台外壳里——
// 删除操作发生在 S3.1 设置页，此时控制台外壳已卸载，挂在外壳里会收不到；
// 实例注册表是内存态全局存在，与外壳是否挂载无关。终端挂断在阶段 3
// 并入 closeServerInstances（方案阶段 3 WBS「服务器删除挂断终端」）。

import { closeServerInstances, currentInstanceFromLocation } from "../features/console/closeInstance";
import { router } from "../router";
import { useServersStore } from "../stores/servers";

/** 应用启动时调用一次：订阅服务器清单变化，处理被删服务器的实例清理。 */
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
