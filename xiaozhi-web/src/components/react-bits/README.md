# React Bits components

`ClickSpark.tsx` is vendored from David Haz's React Bits:
https://github.com/DavidHDev/react-bits/blob/main/src/ts-default/Animations/ClickSpark/ClickSpark.tsx

Retrieved 2026-10-18. Copyright (c) 2026 David Haz. The original MIT + Commons Clause
license is preserved in `LICENSE.md`. This component is used as part of the desktop-pet
application, not distributed as a standalone component product.

The music player also uses the following adaptations of React Bits components by David Haz.

- [Tilted Card](https://reactbits.dev/components/tilted-card) uses the existing pet and album artwork with mouse-driven tilt and subtle glare.
- [Blur Text](https://reactbits.dev/text-animations/blur-text) reveals the title in short segments when the track changes.
- [Click Spark](https://reactbits.dev/animations/click-spark) reuses the vendored component and limits playback sparks to enabled transport buttons.
- [Glare Hover](https://reactbits.dev/animations/glare-hover) sweeps across the album artwork from the side the mouse enters.

The music-player effects use React and CSS with the existing canvas implementation.
