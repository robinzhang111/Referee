export function isReviewInput(target: EventTarget | null) {
  return target instanceof Element && !!target.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"])')
}

export default function ReviewShortcuts({ navigation = false }: { navigation?: boolean }) {
  return <details className="review-shortcuts"><summary>快捷键提示</summary>
    {navigation && <p>J / ↓ 下一条 · K / ↑ 上一条（当前结果页）</p>}
    <p>Space 播放 / 暂停 · 1 正确 · 2 漏判 · 3 错判 · 4 待讨论</p>
    <p>Ctrl+S 保存（输入框内也生效）；切换片段前请先保存。</p>
  </details>
}
