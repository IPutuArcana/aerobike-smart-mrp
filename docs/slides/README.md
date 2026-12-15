# Final-demo slides

`build.js` makes `docs/Aerobike_Final_Demo.pptx`. The speaker script for every slide is in `notes.js`, and it goes into the PowerPoint notes.

To change the script or the slides, edit `notes.js` or `build.js`, then run from this folder:

```
npm install pptxgenjs
node build.js
```

`apply_theme.js` writes the deck's colours into the PowerPoint theme after the build. The diagrams come from `docs/diagrams/` and the screenshots from `docs/screenshots/`.
