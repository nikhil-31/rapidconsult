import React, {useCallback, useEffect, useRef, useState} from "react";
import {Alert, Layout, Button, Table, Tag, Spin, Space, Tooltip} from "antd";
import Sider from "antd/es/layout/Sider";
import Title from "antd/es/typography/Title";
import ConsultationModal from "./ConsultationModal";
import CloseConsultModal from "./CloseConsultModal";
import {
    UserOutlined,
    PlusOutlined,
    CloseCircleOutlined,
    EditOutlined,
    StopOutlined,
} from "@ant-design/icons";
import {ConsultationStatus, getConsultationsByStatus} from "../api/services";
import {Consultation} from "../models/Consultation";
import ConsultationDetailModal from "./ConsultationDetailModal";
import {useOrgLocation} from "../contexts/LocationContext";

const {Content} = Layout;

type MenuKey = "myconsults" | "closed";

const STATUSES_BY_MENU: Record<MenuKey, ConsultationStatus[]> = {
    myconsults: ["pending", "in_progress"],
    closed: ["completed", "closed"],
};

const Consults: React.FC = () => {
    const [modalVisible, setModalVisible] = useState(false);
    const [closeModalVisible, setCloseModalVisible] = useState(false);
    const [detailsVisible, setDetailsVisible] = useState(false);

    const [selectedMenuKey, setSelectedMenuKey] = useState<MenuKey>("myconsults");
    const [consultations, setConsultations] = useState<Consultation[]>([]);
    const [loading, setLoading] = useState(false);
    const [loadError, setLoadError] = useState(false);
    // Only the latest request may update the table (tab or location changed meanwhile)
    const latestRequest = useRef(0);
    const [selectedConsultation, setSelectedConsultation] = useState<Consultation | null>(null);
    const {selectedLocation} = useOrgLocation();

    const handleRowClick = (record: Consultation) => {
        setSelectedConsultation(record);
        setDetailsVisible(true);
    };

    const loadConsultations = useCallback(async (menuKey: MenuKey) => {
        const requestId = ++latestRequest.current;
        const locationId = selectedLocation?.location?.id
            ? String(selectedLocation.location.id)
            : "";
        const organizationId = selectedLocation?.organization?.id
            ? String(selectedLocation.organization.id)
            : "";

        setLoading(true);
        setLoadError(false);
        try {
            // Both statuses of the tab are loaded in parallel, every page of each
            // (the table paginates on the client).
            const lists = await Promise.all(
                STATUSES_BY_MENU[menuKey].map((status) =>
                    getConsultationsByStatus(status, organizationId, locationId)
                )
            );
            if (requestId !== latestRequest.current) return;
            setConsultations(lists.reduce<Consultation[]>((all, list) => all.concat(list), []));
        } catch (error) {
            if (requestId !== latestRequest.current) return;
            console.error("Failed to load consultations:", error);
            setConsultations([]);
            setLoadError(true);
        } finally {
            if (requestId === latestRequest.current) {
                setLoading(false);
            }
        }
    }, [selectedLocation]);

    useEffect(() => {
        if (selectedLocation !== null) {
            loadConsultations(selectedMenuKey);
        }
    }, [selectedMenuKey, selectedLocation, loadConsultations]);

    const handleEdit = (consultation: Consultation) => {
        setSelectedConsultation(consultation);
        setModalVisible(true);
    };

    const handleClose = (consultation: Consultation) => {
        setSelectedConsultation(consultation);
        setCloseModalVisible(true);
    };

    const handleConsultUpdated = () => {
        loadConsultations(selectedMenuKey);
    };

    // Base columns (always visible)
    const baseColumns = [
        {
            title: "Patient",
            dataIndex: "patient_name",
            key: "patient_name",
            render: (text: string) => <strong>{text}</strong>,
        },
        {
            title: "Age",
            dataIndex: "patient_age",
            key: "patient_age",
            width: 80,
        },
        {
            title: "Sex",
            dataIndex: "patient_sex",
            key: "patient_sex",
            width: 100,
            render: (sex: string) =>
                sex ? sex.charAt(0).toUpperCase() + sex.slice(1) : "-",
        },
        {
            title: "Department",
            dataIndex: ["department", "name"],
            key: "department",
        },
        {
            title: "Unit",
            dataIndex: ["unit", "name"],
            key: "unit",
        },
        {
            title: "Referred By",
            dataIndex: ["referred_by_doctor", "user", "name"],
            key: "referredByDoctorName",
        },
        {
            title: "Referred To",
            dataIndex: ["referred_to_doctor", "user", "name"],
            key: "referredToDoctorId",
        },
        {
            title: "Urgency",
            dataIndex: "urgency",
            key: "urgency",
            render: (urgency: string) => {
                const color =
                    urgency === "urgent"
                        ? "red"
                        : urgency === "emergency"
                            ? "volcano"
                            : "blue";
                return <Tag color={color}>{urgency.toUpperCase()}</Tag>;
            },
        },
        {
            title: "Status",
            dataIndex: "status",
            key: "status",
            render: (status: string) => {
                const colorMap: Record<string, string> = {
                    pending: "orange",
                    in_progress: "blue",
                    completed: "green",
                    closed: "default",
                };
                return <Tag color={colorMap[status]}>{status.toUpperCase()}</Tag>;
            },
        },
        {
            title: "Created",
            dataIndex: "created_at",
            key: "created_at",
            render: (date: string) =>
                date
                    ? new Date(date).toLocaleString("en-IN", {
                        dateStyle: "medium",
                        timeStyle: "short",
                    })
                    : "—",
        },
    ];

    // Add Actions column only for My Consults
    const columns =
        selectedMenuKey === "closed"
            ? baseColumns
            : [
                ...baseColumns,
                {
                    title: "Actions",
                    key: "actions",
                    align: "right" as const,
                    render: (_: any, record: Consultation) => (
                        <Space>
                            <Tooltip title="Edit">
                                <Button
                                    type="text"
                                    icon={<EditOutlined/>}
                                    onClick={(e) => {
                                        e.stopPropagation();
                                        handleEdit(record);
                                    }}
                                />
                            </Tooltip>

                            {record.status !== "closed" && (
                                <Tooltip title="Close Consultation">
                                    <Button
                                        type="text"
                                        danger
                                        icon={<StopOutlined/>}
                                        onClick={(e) => {
                                            e.stopPropagation();
                                            handleClose(record);
                                        }}
                                    />
                                </Tooltip>
                            )}
                        </Space>
                    ),
                },
            ];

    const menuItems = [
        {key: "myconsults", label: "My Consults", icon: <UserOutlined/>},
        {key: "closed", label: "Closed", icon: <CloseCircleOutlined/>},
    ];

    return (
        <Layout style={{minHeight: "100vh", background: "#f9f9f9"}}>
            <Sider
                width={250}
                style={{
                    backgroundColor: "#ffffff",
                    borderRight: "1px solid #f0f0f0",
                    paddingTop: 16,
                }}
            >
                {menuItems.map((item) => (
                    <div
                        key={item.key}
                        onClick={() => setSelectedMenuKey(item.key as MenuKey)}
                        style={{
                            padding: "10px 16px",
                            cursor: "pointer",
                            borderRadius: 6,
                            transition: "all 0.2s",
                            display: "flex",
                            alignItems: "center",
                            gap: 10,
                            marginBottom: 6,
                            backgroundColor:
                                selectedMenuKey === item.key ? "#e6f7ff" : "transparent",
                            color: selectedMenuKey === item.key ? "#1890ff" : "inherit",
                            fontWeight: selectedMenuKey === item.key ? 600 : 500,
                        }}
                    >
                        {item.icon}
                        {item.label}
                    </div>
                ))}
            </Sider>

            <Layout>
                <Content style={{padding: "24px"}}>
                    <div
                        style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginBottom: 24,
                        }}
                    >
                        <Title level={3} style={{margin: 0}}>
                            {menuItems.find((i) => i.key === selectedMenuKey)?.label}
                        </Title>

                        {selectedMenuKey === "myconsults" && (
                            <Button
                                type="primary"
                                icon={<PlusOutlined/>}
                                style={{
                                    backgroundColor: "#ff4d4f",
                                    borderColor: "#ff4d4f",
                                }}
                                onClick={() => {
                                    // Never reuse the record of a previously opened modal
                                    setSelectedConsultation(null);
                                    setModalVisible(true);
                                }}
                            >
                                New Consultation
                            </Button>
                        )}
                    </div>

                    {loadError && !loading && (
                        <Alert
                            type="error"
                            showIcon
                            style={{marginBottom: 16}}
                            message="Could not load consultations."
                            action={
                                <Button size="small" onClick={() => loadConsultations(selectedMenuKey)}>
                                    Retry
                                </Button>
                            }
                        />
                    )}

                    {loading ? (
                        <Spin tip="Loading consultations..."/>
                    ) : (
                        <Table
                            dataSource={consultations}
                            columns={columns}
                            rowKey="id"
                            pagination={{pageSize: 8}}
                            bordered
                            onRow={(record) => ({
                                onClick: () => handleRowClick(record),
                                style: {cursor: "pointer"},
                            })}
                            style={{
                                backgroundColor: "#fff",
                                borderRadius: 8,
                            }}
                        />
                    )}
                </Content>
            </Layout>

            <ConsultationModal
                visible={modalVisible}
                onClose={() => {
                    setModalVisible(false);
                    setSelectedConsultation(null);
                }}
                onCreated={handleConsultUpdated}
                consultation={selectedConsultation}
                isEdit={!!selectedConsultation}
            />

            <CloseConsultModal
                visible={closeModalVisible}
                consultationId={selectedConsultation?.id ?? null}
                onClose={() => {
                    setCloseModalVisible(false);
                    setSelectedConsultation(null);
                }}
                onSuccess={handleConsultUpdated}
            />

            <ConsultationDetailModal
                visible={detailsVisible}
                consultation={selectedConsultation}
                onClose={() => {
                    setDetailsVisible(false);
                    setSelectedConsultation(null);
                }}
            />
        </Layout>
    );
};

export default Consults;
