import AppRouter from './router';
import { StyleProvider, type Transformer } from '@ant-design/cssinjs';
import { ConfigProvider, App as AntdApp } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { useLayoutEffect, useMemo } from 'react';
import { useModeTheme } from './store/modeTheme';
import './styles/mode-theme.css';

const antStyleTransformers: Transformer[] = [{
  visit: styles => {
    const rule = '@media (prefers-reduced-motion: reduce)';
    if (!(rule in styles)) return styles;
    const filtered = { ...styles };
    delete filtered[rule];
    return filtered;
  },
}];

const theme = {
  token: {
    colorPrimary: '#5645d4',
    colorInfo: '#5645d4',
    colorSuccess: '#43896e',
    colorWarning: '#ad7c2b',
    colorError: '#c64545',
    borderRadius: 6,
    colorBgContainer: '#ffffff',
    colorBgLayout: '#ffffff',
    fontFamily: `'Microsoft YaHei UI', 'PingFang SC', 'Microsoft YaHei', sans-serif`,
    fontSize: 14,
    colorBorder: '#dededb',
    colorBorderSecondary: '#eeeeec',
    colorFillAlter: '#f7f7f5',
    controlOutline: 'rgba(86, 69, 212, 0.16)',
    colorText: '#37352f',
    colorTextSecondary: '#787671',
  },
  components: {
    Menu: {
      darkItemBg: '#37352f',
      darkSubMenuItemBg: '#37352f',
      darkItemSelectedBg: 'rgba(86, 69, 212, 0.18)',
      darkItemHoverBg: 'rgba(86, 69, 212, 0.08)',
      itemBorderRadius: 8,
      itemSelectedBg: '#eaeae8',
      itemSelectedColor: '#37352f',
      itemHoverBg: '#efefed',
      itemHeight: 44,
    },
    Button: {
      borderRadius: 6,
      controlHeight: 38,
      primaryShadow: 'none',
    },
    Card: {
      borderRadiusLG: 8,
    },
    Input: {
      borderRadius: 6,
      controlHeight: 40,
    },
    Table: {
      borderRadius: 12,
    },
    Modal: {
      borderRadiusLG: 10,
    },
  },
};

function App() {
  const mode = useModeTheme(state => state.mode);
  useLayoutEffect(() => {
    const root = document.documentElement;
    root.dataset.mode = mode.value;
    for (const [key, value] of Object.entries({
      '--mode-accent': mode.accent, '--mode-ink': mode.ink, '--mode-on-accent': mode.onAccent,
      '--mode-tint': mode.tint,
    })) root.style.setProperty(key, value);
  }, [mode]);
  const activeTheme = useMemo(() => ({
    ...theme,
    token: { ...theme.token, colorPrimary: mode.ink, colorLink: mode.ink,
      colorPrimaryBg: mode.tint, controlOutline: mode.tint },
  }), [mode]);
  return (
    <StyleProvider transformers={antStyleTransformers}>
      <ConfigProvider locale={zhCN} theme={activeTheme}>
        <AntdApp className="notion-theme">
          <AppRouter />
        </AntdApp>
      </ConfigProvider>
    </StyleProvider>
  );
}

export default App;
