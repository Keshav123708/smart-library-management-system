// Airbnb JavaScript/React style guide (report Section 1.6).
module.exports = {
  root: true,
  env: { browser: true, es2022: true },
  parserOptions: { ecmaVersion: 'latest', sourceType: 'module', ecmaFeatures: { jsx: true } },
  extends: ['airbnb', 'airbnb/hooks'],
  settings: {
    'import/resolver': { node: { extensions: ['.js', '.jsx'] } },
  },
  rules: {
    'react/react-in-jsx-scope': 'off', // React 17+ automatic JSX runtime
    'react/jsx-uses-react': 'off',
    'react/prop-types': 'off', // plain JS project without prop-types runtime checks
    'react/require-default-props': 'off',
    'react/jsx-props-no-spreading': 'off',
    'react/function-component-definition': ['error', {
      namedComponents: 'function-declaration',
      unnamedComponents: 'arrow-function',
    }],
    'import/extensions': ['error', 'ignorePackages', { js: 'never', jsx: 'never' }],
    'no-console': ['warn', { allow: ['warn', 'error'] }],
    'jsx-a11y/label-has-associated-control': ['error', { assert: 'either' }],
    'max-len': ['error', {
      code: 120, ignoreStrings: true, ignoreTemplateLiterals: true, ignoreUrls: true,
    }],
  },
  ignorePatterns: ['dist/', 'node_modules/'],
};
