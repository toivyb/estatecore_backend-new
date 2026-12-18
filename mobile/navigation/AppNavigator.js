// mobile/navigation/AppNavigator.js
import React from 'react';
import { Platform } from 'react-native';
import { NavigationContainer, createNavigationContainerRef, StackActions } from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { tc } from '../theme';

import SplashScreen          from '../screens/SplashScreen';
import LoginScreen           from '../screens/LoginScreen';
import DashboardScreen       from '../screens/DashboardScreen';
import PropertiesScreen      from '../screens/PropertiesScreen';
import PropertyDetailScreen  from '../screens/PropertyDetailScreen';
import TenantsScreen         from '../screens/TenantsScreen';
import TenantDetailScreen    from '../screens/TenantDetailScreen';
import MaintenanceScreen     from '../screens/MaintenanceScreen';
import StaffScreen           from '../screens/StaffScreen';
import UsersScreen           from '../screens/UsersScreen';
import SettingsScreen        from '../screens/SettingsScreen';
import MyJobsScreen          from '../screens/MyJobsScreen';
import AuditScreen           from '../screens/AuditScreen';
import ClientsScreen         from '../screens/ClientsScreen';
import ClientDetailScreen    from '../screens/ClientDetailScreen';
import ChangePasswordScreen  from '../screens/ChangePasswordScreen';
import MaintenanceDetailScreen from '../screens/MaintenanceDetailScreen';
import GateAccessScreen      from '../screens/GateAccessScreen';
import GatesScreen           from '../screens/GatesScreen';
import CamerasScreen         from '../screens/CamerasScreen';
import PlatesScreen          from '../screens/PlatesScreen';
import TenantHomeScreen      from '../screens/TenantHomeScreen';
import DoorCodesScreen       from '../screens/DoorCodesScreen';
import AssistantScreen       from '../screens/AssistantScreen';

// ── New feature screens ───────────────────────────────────────────────────────
import NotificationsScreen   from '../screens/NotificationsScreen';
import ServerSettingsScreen  from '../screens/ServerSettingsScreen';
import BillsScreen           from '../screens/BillsScreen';
import SignupScreen          from '../screens/SignupScreen';
import PlanScreen            from '../screens/PlanScreen';
import ImportScreen          from '../screens/ImportScreen';
import ResetPasswordScreen   from '../screens/ResetPasswordScreen';
import BroadcastScreen       from '../screens/BroadcastScreen';
import LeasesScreen          from '../screens/LeasesScreen';
import ReportsScreen         from '../screens/ReportsScreen';

// ── AI Insight screens ────────────────────────────────────────────────────────
import HOAScreen              from '../screens/HOAScreen';
import SecurityScreen         from '../screens/SecurityScreen';
import AIInsightsScreen      from '../screens/AIInsightsScreen';
import PropertyInsightScreen from '../screens/PropertyInsightScreen';
import TenantInsightScreen   from '../screens/TenantInsightScreen';

const Stack = createNativeStackNavigator();

// Browser build: keep the address bar / Back button in step with in-app navigation.
// Back/Forward use the history entries React Navigation pushes; typing or reloading a URL always
// starts at Splash, which restores the saved session (screens need params that a URL can't carry).
const leafName = (state) => {
  let s = state;
  while (s && s.routes && s.routes[s.index ?? s.routes.length - 1]) {
    const r = s.routes[s.index ?? s.routes.length - 1];
    if (!r.state) return r.name;
    s = r.state;
  }
  return 'Splash';
};
const linking = Platform.OS === 'web' ? {
  enabled: true,
  prefixes: [],
  getStateFromPath: () => undefined,
  getPathFromState: (state) => `/${leafName(state).toLowerCase()}`,
} : undefined;

const screenOptions = {
  headerStyle: { backgroundColor: 'rgb(10, 10, 10)' },
  headerTintColor: 'rgb(232, 226, 208)',
  headerTitleStyle: { fontWeight: '600', fontSize: 16 },
  headerBackTitleVisible: false,
  contentStyle: { backgroundColor: tc('#0f1117') },
};

const navRef = createNavigationContainerRef();

// Browsers have no pull-to-refresh inside this app, so a downward drag from the top of a screen reloads it.
function usePullToRefresh() {
  React.useEffect(() => {
    if (Platform.OS !== 'web' || typeof document === 'undefined') return undefined;
    let y0 = null;
    const atTop = (el) => { for (let n = el; n && n !== document.body; n = n.parentElement) { if (n.scrollTop > 0) return false; } return true; };
    const start = (e) => { y0 = atTop(e.target) && e.touches.length === 1 ? e.touches[0].clientY : null; };
    const end = (e) => {
      if (y0 == null) return;
      const dy = (e.changedTouches[0] || {}).clientY - y0; y0 = null;
      if (dy > 110 && navRef.isReady()) {
        const r = navRef.getCurrentRoute();
        if (r && !['Login', 'Splash'].includes(r.name)) navRef.dispatch(StackActions.replace(r.name, r.params));
      }
    };
    document.addEventListener('touchstart', start, { passive: true });
    document.addEventListener('touchend', end, { passive: true });
    return () => { document.removeEventListener('touchstart', start); document.removeEventListener('touchend', end); };
  }, []);
}

export default function AppNavigator() {
  usePullToRefresh();
  return (
    <NavigationContainer ref={navRef} linking={linking} documentTitle={{ formatter: () => 'EstateCore' }}>
      <Stack.Navigator initialRouteName="Splash" screenOptions={screenOptions}>

        {/* Auth flow */}
        <Stack.Screen name="Splash" component={SplashScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Login"  component={LoginScreen}  options={{ headerShown: false }} />
        <Stack.Screen name="ResetPassword" component={ResetPasswordScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Signup" component={SignupScreen} options={{ headerShown: false }} />

        {/* Admin / manager screens */}
        <Stack.Screen name="Dashboard"   component={DashboardScreen}   options={{ headerShown: false }} />
        <Stack.Screen name="Properties"  component={PropertiesScreen}  options={{ headerShown: false }} />
        <Stack.Screen name="PropertyDetail"
          component={PropertyDetailScreen}
          options={{ title: 'Property', headerShown: true }}
        />
        <Stack.Screen name="Tenants"     component={TenantsScreen}     options={{ headerShown: false }} />
        <Stack.Screen name="TenantDetail"
          component={TenantDetailScreen}
          options={{ title: 'Tenant', headerShown: true }}
        />
        <Stack.Screen name="Maintenance" component={MaintenanceScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Staff" component={StaffScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Users" component={UsersScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Settings" component={SettingsScreen} options={{ headerShown: false }} />
        <Stack.Screen name="ServerSettings" component={ServerSettingsScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Bills" component={BillsScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Plan" component={PlanScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Import" component={ImportScreen} options={{ headerShown: false }} />
        <Stack.Screen name="MyJobs" component={MyJobsScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Audit" component={AuditScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Clients" component={ClientsScreen} options={{ headerShown: false }} />
        <Stack.Screen name="ClientDetail" component={ClientDetailScreen} options={{ headerShown: false }} />
        <Stack.Screen name="ChangePassword" component={ChangePasswordScreen} options={{ headerShown: false }} />
        <Stack.Screen name="MaintenanceDetail"
          component={MaintenanceDetailScreen}
          options={{ title: 'Request', headerShown: true }}
        />
        <Stack.Screen name="GateAccess"  component={GateAccessScreen}  options={{ headerShown: false }} />
        <Stack.Screen name="Gates"   component={GatesScreen}   options={{ headerShown: false }} />
        <Stack.Screen name="Cameras" component={CamerasScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Plates"  component={PlatesScreen}  options={{ headerShown: false }} />

        {/* Tenant (resident) screen */}
        <Stack.Screen name="TenantHome" component={TenantHomeScreen} options={{ headerShown: false }} />
        <Stack.Screen name="DoorCodes" component={DoorCodesScreen} options={{ title: 'Door Code', headerShown: true }} />
        <Stack.Screen name="Assistant" component={AssistantScreen} options={{ headerShown: false }} />

        {/* ── New feature screens ─────────────────────────────────────────── */}
        <Stack.Screen
          name="Notifications"
          component={NotificationsScreen}
          options={{ title: 'Notifications', headerShown: true }}
        />
        <Stack.Screen
          name="Broadcast"
          component={BroadcastScreen}
          options={{ title: 'Send Message', headerShown: true }}
        />
        <Stack.Screen
          name="Leases"
          component={LeasesScreen}
          options={{ title: 'Leases', headerShown: true }}
        />
        <Stack.Screen
          name="Reports"
          component={ReportsScreen}
          options={{ title: 'Reports & Exports', headerShown: true }}
        />

        <Stack.Screen name="HOA"      component={HOAScreen}      options={{ headerShown: false }} />
        <Stack.Screen name="Security" component={SecurityScreen} options={{ headerShown: false }} />

        {/* ── AI Insight screens ──────────────────────────────────────────── */}
        <Stack.Screen
          name="AIInsights"
          component={AIInsightsScreen}
          options={{ title: 'AI Insights', headerShown: true }}
        />
        <Stack.Screen
          name="PropertyInsight"
          component={PropertyInsightScreen}
          options={{ title: 'Property Analysis', headerShown: true }}
        />
        <Stack.Screen
          name="TenantInsight"
          component={TenantInsightScreen}
          options={{ title: 'Tenant Analysis', headerShown: true }}
        />

      </Stack.Navigator>
    </NavigationContainer>
  );
}
