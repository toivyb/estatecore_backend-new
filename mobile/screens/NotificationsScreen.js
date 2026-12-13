/**
 * NotificationsScreen
 * Shows in-app notifications for the current user (tenant or admin).
 * Unread items are highlighted. Tap to mark read; swipe or long-press to delete.
 */
import React, { useState, useCallback } from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity,
  RefreshControl, Alert,
} from 'react-native';
import { notificationService } from '../api/services';

const TYPE_ICON = {
  late_fee:     '⚠️',
  maintenance:  '🔧',
  payment:      '💳',
  announcement: '📢',
  hoa:          '🏘️',
  camera:       '🎥',
  info:         'ℹ️',
};

const NotifCard = ({ item, onRead, onDelete }) => {
  const icon = TYPE_ICON[item.type] || 'ℹ️';
  const ago  = timeAgo(item.created_at);

  return (
    <TouchableOpacity
      style={[styles.card, !item.is_read && styles.cardUnread]}
      onPress={() => onRead(item.id)}
      onLongPress={() =>
        Alert.alert('Delete Notification', 'Remove this notification?', [
          { text: 'Cancel' },
          { text: 'Delete', style: 'destructive', onPress: () => onDelete(item.id) },
        ])
      }
    >
      <Text style={styles.icon}>{icon}</Text>
      <View style={styles.content}>
        <Text style={styles.title}>{item.title}</Text>
        <Text style={styles.body}>{item.body}</Text>
        <Text style={styles.time}>{ago}</Text>
      </View>
      {!item.is_read && <View style={styles.dot} />}
    </TouchableOpacity>
  );
};

export default function NotificationsScreen() {
  const [notifs, setNotifs]       = useState([]);
  const [loading, setLoading]     = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async (pull = false) => {
    if (pull) setRefreshing(true); else setLoading(true);
    try {
      const data = await notificationService.getAll();
      setNotifs(data);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false); setRefreshing(false);
    }
  }, []);

  React.useEffect(() => { load(); }, [load]);

  const markRead = async (id) => {
    await notificationService.markRead(id);
    setNotifs(prev =>
      prev.map(n => n.id === id ? { ...n, is_read: true } : n)
    );
  };

  const markAllRead = async () => {
    await notificationService.markAllRead();
    setNotifs(prev => prev.map(n => ({ ...n, is_read: true })));
  };

  const deleteNotif = async (id) => {
    await notificationService.delete(id);
    setNotifs(prev => prev.filter(n => n.id !== id));
  };

  const unread = notifs.filter(n => !n.is_read).length;

  return (
    <View style={styles.container}>
      <View style={styles.header}>
        <Text style={styles.heading}>
          Notifications{unread > 0 ? ` (${unread})` : ''}
        </Text>
        {unread > 0 && (
          <TouchableOpacity onPress={markAllRead}>
            <Text style={styles.readAll}>Mark all read</Text>
          </TouchableOpacity>
        )}
      </View>

      <FlatList
        data={notifs}
        keyExtractor={i => String(i.id)}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => load(true)}
            tintColor="#4f8ef7"
          />
        }
        ListEmptyComponent={
          <View style={styles.empty}>
            <Text style={styles.emptyText}>
              {loading ? 'Loading…' : 'No notifications yet'}
            </Text>
          </View>
        }
        renderItem={({ item }) => (
          <NotifCard item={item} onRead={markRead} onDelete={deleteNotif} />
        )}
        contentContainerStyle={notifs.length === 0 && styles.emptyList}
      />
    </View>
  );
}

function timeAgo(isoString) {
  const diff = Date.now() - new Date(isoString).getTime();
  const mins  = Math.floor(diff / 60000);
  if (mins < 1)  return 'Just now';
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}

const styles = StyleSheet.create({
  container:   { flex: 1, backgroundColor: '#0f1117' },
  header:      { flexDirection: 'row', justifyContent: 'space-between',
                 alignItems: 'center', padding: 16 },
  heading:     { color: '#e2e8f0', fontSize: 20, fontWeight: '700' },
  readAll:     { color: '#4f8ef7', fontSize: 14 },
  card:        { flexDirection: 'row', backgroundColor: '#13161f',
                 marginHorizontal: 16, marginBottom: 8, borderRadius: 12,
                 padding: 14, alignItems: 'flex-start' },
  cardUnread:  { backgroundColor: '#1a1f30',
                 borderLeftWidth: 3, borderLeftColor: '#4f8ef7' },
  icon:        { fontSize: 22, marginRight: 12, marginTop: 2 },
  content:     { flex: 1 },
  title:       { color: '#e2e8f0', fontSize: 15, fontWeight: '600', marginBottom: 4 },
  body:        { color: '#94a3b8', fontSize: 13, lineHeight: 18, marginBottom: 6 },
  time:        { color: '#475569', fontSize: 11 },
  dot:         { width: 8, height: 8, borderRadius: 4, backgroundColor: '#4f8ef7',
                 marginLeft: 8, marginTop: 6 },
  empty:       { flex: 1, alignItems: 'center', paddingTop: 80 },
  emptyText:   { color: '#475569', fontSize: 16 },
  emptyList:   { flex: 1 },
});
