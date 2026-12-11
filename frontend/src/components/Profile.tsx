import React, {useCallback, useEffect, useState} from 'react';
import {Address} from "../models/Address";
import ProfileDetails from './ProfileDetails';
import {ProfileData} from "../models/ProfileData";
import {Button, Card, Col, Result, Row, Skeleton} from 'antd';
import {getProfile} from "../api/services";

interface AllowedLocation {
    name: string;
    organization_name: string;
    address: Address;
}

const Profile = () => {
    const [profile, setProfile] = useState<ProfileData | null>(null);
    const [loadFailed, setLoadFailed] = useState(false);

    const fetchProfile = useCallback(async () => {
        setLoadFailed(false);
        try {
            const profileData = await getProfile();
            setProfile(profileData);
        } catch (err) {
            console.error('Failed to load profile', err);
            setLoadFailed(true);
        }
    }, []);

    useEffect(() => {
        fetchProfile();
    }, [fetchProfile]);

    if (!profile && loadFailed) {
        return (
            <div style={{maxWidth: 960, margin: '0 auto', padding: 24}}>
                <Result
                    status="error"
                    title="Could not load your profile"
                    subTitle="Check your connection and try again."
                    extra={
                        <Button type="primary" danger onClick={fetchProfile}>
                            Retry
                        </Button>
                    }
                />
            </div>
        );
    }

    if (!profile) {
        return (
            <div style={{maxWidth: 960, margin: '0 auto', padding: 24}}>
                {/* Header Card Skeleton */}
                <Card style={{marginBottom: 20}}>
                    <Row justify="space-between" align="middle">
                        <Col>
                            <Row gutter={16} align="middle">
                                <Col>
                                    <Skeleton.Avatar active size={96} shape="circle"/>
                                </Col>
                                <Col>
                                    <Skeleton.Input active style={{width: 200, height: 32}}/>
                                </Col>
                            </Row>
                        </Col>
                        <Col>
                            <Skeleton.Button active style={{width: 100, height: 32}}/>
                        </Col>
                    </Row>
                </Card>

                {/* Bio Card Skeleton */}
                <Card style={{marginBottom: 20}}>
                    <Skeleton active paragraph={{rows: 3, width: ['80%', '60%', '90%']}}/>
                </Card>

                {/* Contacts Card Skeleton */}
                <Card>
                    <Skeleton active paragraph={{rows: 4, width: '100%'}}/>
                </Card>
            </div>
        );
    }

    const allowedLocations: AllowedLocation[] = profile.organizations.flatMap(org =>
        org.allowed_locations.map(loc => ({
            name: loc.name,
            organization_name: org.organization.name,
            address: loc.address
        }))
    );

    return (
        <div style={{maxWidth: 960, margin: '0 auto', padding: 24}}>
            <ProfileDetails
                id={profile?.id}
                name={profile.name}
                email={profile.email}
                profilePicture={profile.profile_picture}
                contacts={profile.contacts}
                locations={allowedLocations}
                showEditProfile={true}
                profile={profile}
                startConversation={false}
            />
        </div>
    );
};

export default Profile;
