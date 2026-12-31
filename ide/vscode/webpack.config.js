//@ts-check

const path = require('path');
const webpack = require('webpack');

//@ts-check
/** @typedef {import('webpack').Configuration} WebpackConfig **/

/** @type WebpackConfig */
const extensionConfig = {
  // Named so that webpack-cli says which compiler started and finished: the
  // `npm: watch` task's problem matcher waits for this one's "finished" before
  // the debug launch starts the Extension Development Host, which loads
  // `dist/extension.js` straight away -- and not for the viewer's, which is
  // built beside it and read only once a panel opens.
  name: 'extension',
  target: 'node', // vscode extensions run in a Node.js-context 📖 -> https://webpack.js.org/configuration/node/
  mode: 'none', // this leaves the source code as close as possible to the original (when packaging we set this to 'production')

  entry: './src/extension.ts', // the entry point of this extension, 📖 -> https://webpack.js.org/configuration/entry-context/
  output: {
    // the bundle is stored in the 'dist' folder (check package.json), 📖 -> https://webpack.js.org/configuration/output/
    path: path.resolve(__dirname, 'dist'),
    filename: 'extension.js',
    libraryTarget: 'commonjs2',
  },
  externals: {
    vscode: 'commonjs vscode', // the vscode-module is created on-the-fly and must be excluded. Add other modules that cannot be webpack'ed, 📖 -> https://webpack.js.org/configuration/externals/
    // modules added here also need to be added in the .vscodeignore file
  },
  resolve: {
    // support reading TypeScript and JavaScript files, 📖 -> https://github.com/TypeStrong/ts-loader
    extensions: ['.ts', '.js'],
  },
  module: {
    rules: [
      {
        test: /\.ts$/,
        exclude: /node_modules/,
        use: [
          {
            loader: 'ts-loader',
          },
        ],
      },
      {
        test: /\.css$/,
        use: [
          'style-loader',
          'css-loader'
        ]
      }
    ],
  },
  devtool: 'source-map',
  infrastructureLogging: {
    level: 'log', // enables logging required for problem matchers
  },
};

/**
 * A webview's renderer, bundled separately from the extension: the Digital
 * Thread's ('viewer') or the Quotes view's ('quotes').
 *
 * It runs inside a webview, which is a browser context: it must not be built for
 * 'node' (no require, no Buffer) and it must be fully self-contained, because
 * the panel's CSP forbids loading anything from a CDN. That is why three.js is
 * bundled in rather than linked.
 *
 * @param {string} name
 * @returns {WebpackConfig}
 */
const webviewConfig = (name) => ({
  name,
  target: 'web',
  mode: 'none',

  entry: `./src/webview/${name}.ts`,
  output: {
    path: path.resolve(__dirname, 'dist'),
    filename: `${name}.js`,
  },
  resolve: {
    extensions: ['.ts', '.js'],
  },
  module: {
    rules: [
      {
        test: /\.ts$/,
        exclude: /node_modules/,
        use: [
          {
            loader: 'ts-loader',
            options: {
              // three.js ships its addons as ES modules only, which the
              // extension's CommonJS configuration cannot import.
              configFile: 'tsconfig.webview.json',
            },
          },
        ],
      },
    ],
  },
  plugins: [
    // One file, whatever a dependency imports lazily: the panel's CSP admits
    // only the one script it names (by its nonce), so a chunk webpack split
    // off to fetch later would never load. Video.js has such imports.
    new webpack.optimize.LimitChunkCountPlugin({ maxChunks: 1 }),
  ],
  devtool: 'source-map',
  infrastructureLogging: {
    level: 'log',
  },
});

module.exports = [extensionConfig, webviewConfig('viewer'), webviewConfig('quotes')];
