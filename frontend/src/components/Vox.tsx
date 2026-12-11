import React, {useCallback, useContext, useEffect, useRef, useState, UIEvent} from "react";
import {AuthContext} from "../contexts/AuthContext";
import {NotificationContext} from "../contexts/NotificationContext";
import {Layout, Typography, List, Skeleton, Input, Button} from "antd";
import {useOrgLocation} from "../contexts/LocationContext";
import {useLocation, useNavigate} from "react-router-dom";
import {getActiveConversationDetail, getActiveConversations, startDirectConversation} from "../api/services";
import {SearchOutlined, MessageOutlined} from "@ant-design/icons";
import {Conversation} from "../models/ActiveConversation";
import {Message} from "../models/Message";
import ConversationListItem from "./ConversationListItem";
import ChatView from "./ChatView";
import {UserModel} from "../models/UserModel";
import StartConversationModal from "./StartConversationModal";
import {
    applyIncomingMessage,
    dedupeConversations,
    findConversation,
    markConversationRead,
    MessageNotification,
    prependConversation,
} from "../chat/chatLogic";

const {Sider, Content} = Layout;
const {Title, Text} = Typography;

const SEARCH_DEBOUNCE_MS = 500;

const Vox: React.FC = () => {
    const {user} = useContext(AuthContext);
    const {subscribeToMessageNotifications} = useContext(NotificationContext);
    const routerLocation = useLocation();
    const navigate = useNavigate();
    const {selectedLocation} = useOrgLocation();

    // conversationsRef is the source of truth so that socket events and fetch
    // results handled before the next render build on each other.
    const [conversations, setConversations] = useState<Conversation[]>([]);
    const conversationsRef = useRef<Conversation[]>([]);
    const updateConversations = useCallback(
        (update: (prev: Conversation[]) => Conversation[]) => {
            const next = update(conversationsRef.current);
            if (next !== conversationsRef.current) {
                conversationsRef.current = next;
                setConversations(next);
            }
        },
        []
    );

    const [activeConversation, setActiveConversation] = useState<Conversation | null>(null);
    const activeConversationIdRef = useRef<string | null>(null);
    activeConversationIdRef.current = activeConversation
        ? String(activeConversation.conversationId)
        : null;

    const [totalConversations, setTotalConversations] = useState<number>(0);
    const [loading, setLoading] = useState<boolean>(false);
    const [page, setPage] = useState<number>(1);
    const [hasMore, setHasMore] = useState<boolean>(true);
    const [searchTerm, setSearchTerm] = useState<string>("");
    // The term the list is currently filtered by (searchTerm, debounced).
    const [appliedSearch, setAppliedSearch] = useState<string>("");
    const appliedSearchRef = useRef("");
    appliedSearchRef.current = appliedSearch;
    const [modalOpen, setModalOpen] = useState(false);

    const listRef = useRef<HTMLDivElement | null>(null);
    // Each list request gets a number; only the latest one may touch state.
    const requestSeqRef = useRef(0);
    // Conversations being fetched because a notification named one not in the list.
    const fetchingMissingRef = useRef(new Set<string>());

    const userId = user?.id;

    const fetchConversations = useCallback(
        async (pageNum: number, append: boolean, search: string) => {
            if (!userId || !selectedLocation) return;

            // A newer request always supersedes an older one, so a search typed
            // while the list is loading is never dropped.
            const seq = ++requestSeqRef.current;
            setLoading(true);
            try {
                const data = await getActiveConversations(
                    userId,
                    selectedLocation.organization.id,
                    selectedLocation.location.id,
                    pageNum,
                    search
                );
                if (seq !== requestSeqRef.current) return;

                const merged = dedupeConversations(
                    append ? [...conversationsRef.current, ...data.results] : data.results
                );
                updateConversations(() => merged);
                setTotalConversations(data.count);
                setPage(pageNum);
                // Decided from this response, not from a stale copy of the list.
                setHasMore(
                    data.results.length > 0 &&
                    (data.next !== undefined ? !!data.next : merged.length < data.count)
                );
            } catch (err) {
                if (seq !== requestSeqRef.current) return;
                console.error("Error fetching conversations:", err);
                if (!append) {
                    // e.g. the API answers 400 for a user with no conversations
                    updateConversations(() => []);
                    setTotalConversations(0);
                }
                setHasMore(false);
            } finally {
                if (seq === requestSeqRef.current) {
                    setLoading(false);
                }
            }
        },
        [userId, selectedLocation, updateConversations]
    );

    // Debounce the search box. Clearing it applies at once, which reloads the
    // unfiltered list.
    useEffect(() => {
        const term = searchTerm.trim();
        if (!term) {
            setAppliedSearch("");
            return;
        }
        const timer = setTimeout(() => setAppliedSearch(term), SEARCH_DEBOUNCE_MS);
        return () => clearTimeout(timer);
    }, [searchTerm]);

    // Initial load, and reload when the user, org/location or search changes
    useEffect(() => {
        void fetchConversations(1, false, appliedSearch);
    }, [fetchConversations, appliedSearch]);

    const openConversation = useCallback(
        (conversation: Conversation) => {
            setActiveConversation(conversation);
            // Opening it is reading it; the server confirms via the chat socket.
            updateConversations((prev) =>
                markConversationRead(prev, String(conversation.conversationId))
            );
        },
        [updateConversations]
    );

    const fetchConversationDetail = useCallback(
        async (conversationId: string): Promise<Conversation | null> => {
            if (!userId || !selectedLocation) return null;
            const detail = await getActiveConversationDetail(
                userId,
                conversationId,
                selectedLocation.location.id,
                selectedLocation.organization.id
            );
            return detail || null;
        },
        [userId, selectedLocation]
    );

    const openConversationById = useCallback(
        async (conversationId: string) => {
            const found = findConversation(conversationsRef.current, conversationId);
            if (found) {
                openConversation(found);
                return;
            }
            try {
                const detail = await fetchConversationDetail(conversationId);
                if (detail) {
                    updateConversations((prev) => prependConversation(prev, detail));
                    openConversation(detail);
                }
            } catch (error) {
                console.error("Error fetching conversation detail:", error);
            }
        },
        [fetchConversationDetail, openConversation, updateConversations]
    );

    // Open the conversation named by ?conversation= (push notification click),
    // then drop the parameter so a later click on the same notification
    // changes the URL again and re-opens it.
    useEffect(() => {
        const params = new URLSearchParams(routerLocation.search);
        const conversationId = params.get("conversation");
        if (!conversationId || !userId || !selectedLocation) {
            return;
        }
        params.delete("conversation");
        const rest = params.toString();
        navigate(
            {pathname: routerLocation.pathname, search: rest ? `?${rest}` : ""},
            {replace: true}
        );
        void openConversationById(conversationId);
    }, [routerLocation.search, routerLocation.pathname, userId, selectedLocation, navigate, openConversationById]);

    // A message was added to a conversation: refresh its preview and move it up.
    const handleIncomingMessage = useCallback(
        (conversationId: string, message: Message, incrementUnread: boolean) => {
            updateConversations((prev) =>
                applyIncomingMessage(prev, conversationId, message, {incrementUnread})
            );
        },
        [updateConversations]
    );

    // Messages from other people in any conversation, open or not.
    useEffect(() => {
        const onNotification = ({conversationId, message}: MessageNotification) => {
            const isOpen = activeConversationIdRef.current === conversationId;

            if (findConversation(conversationsRef.current, conversationId)) {
                handleIncomingMessage(conversationId, message, !isOpen);
                return;
            }

            // Not in the list: brand new, or on a page not loaded yet. Ask
            // the server for the top of the list as currently filtered (org,
            // location, search) and take the conversation from there, so one
            // that does not belong in this view is never added.
            if (!userId || !selectedLocation || fetchingMissingRef.current.has(conversationId)) {
                return;
            }
            fetchingMissingRef.current.add(conversationId);
            const seq = requestSeqRef.current;
            getActiveConversations(
                userId,
                selectedLocation.organization.id,
                selectedLocation.location.id,
                1,
                appliedSearchRef.current
            )
                .then((data) => {
                    // Skip if the list was reloaded meanwhile: that reload
                    // already reflects the message.
                    if (seq !== requestSeqRef.current) return;
                    const fresh = findConversation(data.results ?? [], conversationId);
                    if (!fresh || findConversation(conversationsRef.current, conversationId)) {
                        return;
                    }
                    // The server copy already has this message as lastMessage
                    // and counts it as unread.
                    updateConversations((prev) => prependConversation(prev, fresh));
                    if (typeof data.count === "number") {
                        setTotalConversations(data.count);
                    }
                })
                .catch((error) => {
                    console.error("Error fetching conversation for notification:", error);
                })
                .finally(() => {
                    fetchingMissingRef.current.delete(conversationId);
                });
        };
        return subscribeToMessageNotifications(onNotification);
    }, [subscribeToMessageNotifications, handleIncomingMessage, updateConversations, userId, selectedLocation]);

    // load more when scrolling
    const handleScroll = (e: UIEvent<HTMLDivElement>) => {
        const {scrollTop, clientHeight, scrollHeight} = e.currentTarget;
        if (scrollHeight - scrollTop <= clientHeight + 50 && hasMore && !loading) {
            void fetchConversations(page + 1, true, appliedSearch);
        }
    };

    const handleSelectUser = async (selectedUser: UserModel) => {
        try {
            if (!user || !selectedLocation) return;

            // Step 1: Check if a direct conversation already exists with this user
            const existing = conversationsRef.current.find(
                (c) =>
                    c.conversationType === "direct" &&
                    c.directMessage?.otherParticipantId === selectedUser.id.toString()
            );

            if (existing) {
                openConversation(existing);
                return;
            }

            // Step 2: Create a new DM (the API returns the existing one if there is one)
            const response = await startDirectConversation(
                user.id,
                selectedUser.id,
                selectedLocation.organization.id.toString(),
                selectedLocation.location.id.toString()
            );

            // Step 3: Load it, put it at the top of the list and open it
            await openConversationById(String(response.conversation_id));
        } catch (error) {
            console.error("Error selecting user:", error);
        }
    };

    const handleOnCreateGroup = () => {
        void fetchConversations(1, false, appliedSearch);
    };

    return (
        <Layout style={{height: 'calc(100vh - 64px)', background: '#f9f9f9'}}>
            <Sider width={350} style={{backgroundColor: '#ffffff', borderRight: '1px solid #f0f0f0'}}>
                <div style={{padding: 16, height: '100%', display: 'flex', flexDirection: 'column'}}>
                    {/* Header row: Title + Button */}
                    <div
                        style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            marginBottom: 20,
                        }}
                    >
                        <Title level={5} style={{margin: 0}}>
                            Conversations {totalConversations ? `- ${totalConversations}` : ''}
                        </Title>

                        {/* ➕ Add Conversation Button */}
                        <Button
                            type="primary"
                            size="large"
                            icon={<MessageOutlined/>}
                            style={{
                                backgroundColor: '#ff4d4f',
                                borderColor: '#ff4d4f',
                            }}
                            onClick={() => setModalOpen(true)}
                        />

                        <StartConversationModal
                            open={modalOpen}
                            onClose={() => setModalOpen(false)}
                            onSelectUser={handleSelectUser}
                            onCreateGroup={handleOnCreateGroup}
                        />
                    </div>

                    {/* 🔎 Auto Search Input */}
                    <Input
                        placeholder="Search conversations"
                        allowClear
                        prefix={<SearchOutlined style={{color: "red"}}/>}
                        value={searchTerm}
                        onChange={(e) => setSearchTerm(e.target.value)}
                        style={{
                            marginBottom: 12,
                            borderColor: "red",
                        }}
                    />

                    <div
                        ref={listRef}
                        style={{flex: 1, overflowY: 'auto'}}
                        onScroll={handleScroll}
                    >
                        <List
                            itemLayout="horizontal"
                            dataSource={conversations}
                            renderItem={(conv) => (
                                <ConversationListItem
                                    conv={conv}
                                    userId={user?.id}
                                    activeConversation={activeConversation}
                                    onSelect={openConversation}
                                />
                            )}
                        />
                        {loading && (
                            <div style={{padding: 12}}>
                                <Skeleton active avatar title={false} paragraph={{rows: 1}}/>
                                <Skeleton active avatar title={false} paragraph={{rows: 1}}/>
                            </div>
                        )}
                    </div>
                </div>
            </Sider>

            <Layout>
                <Content style={{background: '#fff'}}>
                    {activeConversation ? (
                        <ChatView
                            key={activeConversation.conversationId}
                            conversation={activeConversation}
                            onNewMessage={(convId, message) =>
                                handleIncomingMessage(convId, message, false)
                            }
                            onConversationRead={(convId, lastReadAt) =>
                                updateConversations((prev) =>
                                    markConversationRead(prev, convId, lastReadAt)
                                )
                            }
                        />
                    ) : (
                        <div style={{padding: 24}}>
                            <Text type="secondary">Select a conversation to start chatting</Text>
                        </div>
                    )}
                </Content>
            </Layout>
        </Layout>
    );
};

export default Vox;
