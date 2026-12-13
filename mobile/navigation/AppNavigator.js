// mobile/navigation/AppNavigator.js
import React from 'react';
import { NavigationContainer } from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';

import SplashScreen          from '../screens/SplashScreen';
import LoginScreen           from '../screens/LoginScreen';
import DashboardScreen       from '../screens/DashboardScreen';
import PropertiesScreen      from '../screens/PropertiesScreen';
import PropertyDetailScreen  from '../screens/PropertyDetailScreen';
import TenantsScreen         from '../screens/TenantsScreen';
import TenantDetailScreen    from '../screens/TenantDetailScreen';
import MaintenanceScreen     from '../screens/MaintenanceScreen';
import MaintenanceDetailScreen from '../screens/MaintenanceDetailScreen';
import GateAccessScreen      from '../screens/GateAccessScreen';
import TenantHomeScreen      from '../screens/TenantHomeScreen';

// ── New feature screens ───────────────────────────────────────────────────────
import NotificationsScreen   from '../screens/NotificationsScreen';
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

const screenOptions = {
  headerStyle: { backgroundColor: '#13161f' },
  headerTintColor: '#e2e8f0',
  headerTitleStyle: { fontWeight: '600', fontSize: 16 },
  headerBackTitleVisible: false,
  contentStyle: { backgroundColor: '#0f1117' },
};

export default function AppNavigator() {
  return (
    <NavigationContainer>
      <Stack.Navigator initialRouteName="Splash" screenOptions={screenOptions}>

        {/* Auth flow */}
        <Stack.Screen name="Splash" component={SplashScreen} options={{ headerShown: false }} />
        <Stack.Screen name="Login"  component={LoginScreen}  options={{ headerShown: false }} />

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
        <Stack.Screen name="MaintenanceDetail"
          component={MaintenanceDetailScreen}
          options={{ title: 'Request', headerShown: true }}
        />
        <Stack.Screen name="GateAccess"  component={GateAccessScreen}  options={{ headerShown: false }} />

        {/* Tenant (resident) screen */}
        <Stack.Screen name="TenantHome" component={TenantHomeScreen} options={{ headerShown: false }} />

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
