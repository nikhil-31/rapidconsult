import React from "react";
import {List, Button, Tooltip} from "antd";
import {RollbackOutlined} from "@ant-design/icons";
import {Message} from "../models/Message";
import {getReadState} from "../chat/chatLogic";

interface ChatBubbleProps {
    msg: Message;
    userId: string | undefined;
    setReplyTo: (msg: Message) => void;
    /** Group chats show "Read by N" instead of a plain read tick. */
    isGroup?: boolean;
    /** Participants other than the sender; lets a group show "Read by everyone". */
    recipientCount?: number;
}

export const ChatBubble: React.FC<ChatBubbleProps> = ({
                                                          msg,
                                                          userId,
                                                          setReplyTo,
                                                          isGroup = false,
                                                          recipientCount,
                                                      }) => {
    const mine = userId !== undefined && String(msg.senderId) === String(userId);
    const isConsult = msg.type === "consult";
    // Read receipts are only shown to the sender, on their own messages.
    const readState = mine ? getReadState(msg, isGroup, recipientCount) : null;
    const wasRead = !!readState && readState.status !== "sent";

    // Helper to format consult message content
    const renderConsultContent = (content: string) => {
        const lines = content.split("\n").filter(line => line.trim() !== "");
        return (
            <div className="space-y-1">
                {lines.map((line, index) => {
                    const [label, value] = line.split(":").map(s => s.trim());
                    return (
                        <div key={index}>
                            <span className="text-white/80">{label}:</span>{" "}
                            <span className="font-semibold text-white">{value}</span>
                        </div>
                    );
                })}
            </div>
        );
    };

    return (
        <List.Item
            key={msg.id}
            id={`message-${msg.id}`}
            style={{padding: 0, border: "none", background: "transparent"}}
        >
            {/* Full-width row that controls left/right placement */}
            <div className={`w-full flex ${mine ? "justify-end" : "justify-start"} my-1`}>
                <div className="flex flex-col max-w-[75%] sm:max-w-[65%] md:max-w-[55%]">
                    {msg.replyTo && (
                        <div
                            className="text-xs text-gray-600 bg-gray-100 border-l-2 border-red-500 pl-2 pr-3 py-1 rounded mb-1 max-w-xs cursor-pointer hover:bg-gray-200 transition"
                            onClick={() => {
                                const el = document.getElementById(`message-${msg.replyTo?.id}`);
                                if (el) {
                                    el.scrollIntoView({behavior: "smooth", block: "center"});
                                    const originalBg = el.style.backgroundColor;
                                    el.style.backgroundColor = "#FEF3C7";
                                    setTimeout(() => {
                                        el.style.backgroundColor = originalBg;
                                    }, 2000);
                                }
                            }}
                        >
                            <div className="italic text-gray-500">Replying to:</div>
                            <div>
                                <div className="font-semibold">{msg.replyTo.senderName}</div>
                                <div className="text-gray-700">{msg.replyTo.content}</div>
                            </div>
                        </div>
                    )}

                    {/* Message bubble */}
                    <div
                        className={`p-2 rounded-2xl shadow max-w-xs break-words ${
                            msg.type === "consult"
                                ? "bg-red-500 text-white"
                                : mine
                                    ? "bg-white text-gray-900 rounded-br-sm text-right"
                                    : "bg-white text-gray-900 rounded-bl-sm text-left"
                        }`}
                    >
                        <div
                            className={`font-semibold text-[11px] mb-1 ${
                                msg.type === "consult" ? "opacity-90" : "opacity-80"
                            }`}
                        >
                            {msg.senderName}
                        </div>

                        {/* Media / attachments */}
                        {msg.media?.url ? (
                            msg.media.mimeType?.startsWith("image/") ? (
                                <a href={msg.media.url} target="_blank" rel="noopener noreferrer">
                                    <img
                                        src={msg.media.url}
                                        alt={msg.media.filename || "image"}
                                        className="max-w-full mt-2 rounded-lg"
                                    />
                                </a>
                            ) : (
                                <a
                                    href={msg.media.url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className={`mt-2 block underline ${
                                        msg.type === "consult"
                                            ? "text-blue-200"
                                            : "text-blue-500"
                                    }`}
                                >
                                    {msg.media.filename || "Download file"}
                                </a>
                            )
                        ) : null}

                        {/* Message content */}
                        {msg.content && (
                            <div className="whitespace-pre-wrap break-words">
                                {msg.type === "consult"
                                    ? renderConsultContent(msg.content)
                                    : msg.content}
                            </div>
                        )}

                        {/* Timestamp and, on my own messages, read state */}
                        {(msg.timestamp || readState) && (
                            <div
                                className={`text-[10px] mt-1 flex items-center justify-end gap-1 ${
                                    isConsult ? "text-white/70" : "text-gray-400"
                                }`}
                            >
                                {msg.timestamp && (
                                    <span>
                                        {new Date(msg.timestamp).toLocaleString([], {
                                            month: "short",
                                            day: "numeric",
                                            hour: "2-digit",
                                            minute: "2-digit",
                                        })}
                                    </span>
                                )}
                                {readState && (
                                    <span
                                        data-testid="read-state"
                                        data-read-status={readState.status}
                                        title={readState.label}
                                        aria-label={readState.label}
                                        className={
                                            wasRead
                                                ? isConsult
                                                    ? "text-white font-semibold"
                                                    : "text-blue-500 font-semibold"
                                                : undefined
                                        }
                                    >
                                        {wasRead ? "✓✓" : "✓"}
                                        {isGroup && wasRead ? ` ${readState.label}` : ""}
                                    </span>
                                )}
                            </div>
                        )}
                    </div>

                    {/* Reply button */}
                    <div className={`mt-1 ${mine ? "self-end" : "self-start"}`}>
                        <Tooltip title="Reply">
                            <Button
                                size="small"
                                type="text"
                                icon={<RollbackOutlined/>}
                                onClick={() => setReplyTo(msg)}
                            />
                        </Tooltip>
                    </div>
                </div>
            </div>
        </List.Item>
    );
};
